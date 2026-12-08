"""Metro station photo picker checks with a synthetic image.
Run: python tests/test_metro_photos.py (requires Playwright and Chromium).
"""
import base64
import functools
import http.server
import os
import threading
from playwright.sync_api import sync_playwright, expect
from test_plan_map import ROOT, QuietServer, fixture

# 1x1 PNG
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')


def run(browser, origin, width):
    context = browser.new_context(viewport={'width': width, 'height': 844}, reduced_motion='reduce')
    context.route('**/*', lambda r: r.continue_() if r.request.url.startswith(origin) else r.abort())
    page = context.new_page()
    metro = fixture()
    metro['caches'] = {'GCBJ756': dict(metro['caches']['GCONE'], code='GCBJ756', name='Metro Grand Tour')}
    metro['prog'] = {}
    metro['trips'] = []
    metro['ui'].update(tab='field', fieldCache='GCBJ756')
    page.goto(origin)
    page.evaluate('(d)=>localStorage.setItem("gfs2",JSON.stringify(d))', metro)
    page.reload()
    station = page.locator('#metro-station-0')
    station.locator(':scope > summary').click()
    picker = station.locator('input[data-metro-photo="0"]')
    # A photo-library picker: no capture attribute, so the OS does not force the camera.
    assert picker.get_attribute('capture') is None
    assert picker.get_attribute('accept') == 'image/*'
    assert picker.get_attribute('multiple') is not None
    expect(station.locator('label.metro-camera')).to_contain_text('Choose photo')
    picker.set_input_files(files=[{'name': 'pylon.png', 'mimeType': 'image/png', 'buffer': PNG}])
    # Attaching completes the station and stores the image against its question.
    page.wait_for_function('()=>document.querySelector(\'[data-metro-check="0"]\').checked')
    page.reload()
    station = page.locator('#metro-station-0')
    station.evaluate('el=>el.open=true')
    expect(station.locator('.metro-thumbs .thumb')).to_have_count(1)
    expect(station.locator('label.metro-camera')).to_contain_text('Attach another photo')
    assert page.evaluate('()=>JSON.parse(localStorage.getItem("gfs2")).caches.GCBJ756.images.filter(i=>i.qid==="q1").length') == 1
    station.locator('.metro-thumbs .thumb').click()
    expect(page.locator('#vwimg')).to_be_visible()
    context.close()
    print(f'{width}px: Metro photo picker, station thumbnails and saved station image passed')


if __name__ == '__main__':
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(QuietServer, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH', '/usr/bin/chromium'), args=['--no-sandbox'])
            for width in (390, 1280):
                run(browser, f'http://127.0.0.1:{server.server_port}', width)
            browser.close()
    finally:
        server.shutdown()
