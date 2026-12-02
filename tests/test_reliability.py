"""Synthetic regressions for import, portable data, stage editing and media."""
import functools
import http.server
import os
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright
from test_plan_map import ROOT, QuietServer

FIXTURE = {
    "format": "geocache-field-save", "version": 2,
    "caches": [
        {
            "code": "GCAUDIT", "name": "Audit", "type": "Multi",
            "lat": 38.8, "lon": -77.1,
            "stages": [
                {"id": "s1", "title": "First", "desc": "Original first description",
                 "inputs": [{"id": "inputA", "l": "Count", "L": "A", "num": True}],
                 "choices": [], "N": "38 48.00A", "W": "77 06.000",
                 "custom_stage_metadata": {"preserved": True}},
                {"id": "s2", "title": "Second", "inputs": [], "choices": []},
            ],
            "waypoints": [
                {"prefix": "01", "name": "Stop one", "stage": "s1",
                 "description": "Original waypoint description", "lat": 38.8, "lon": -77.1,
                 "custom_waypoint_metadata": {"preserved": True}},
                {"prefix": "02", "name": "Parking", "type": "Parking",
                 "lat": 38.81, "lon": -77.11},
            ],
            "images": [{"id": "audit-image", "name": "Test image"}],
        },
        {"code": "GCOTHER", "name": "Other", "type": "Traditional",
         "images": [{"id": "other-image", "name": "Other image"}]},
    ],
    "trips": [{"id": "audit-trip", "name": "Audit trip", "codes": ["GCAUDIT"]}],
    "prog": {"GCAUDIT": {"st": {"s1": {"in": {"0": "3"}, "done": False}}}},
    "recovery": {"GCAUDIT": [], "GCOTHER": []},
    "conflicts": [{"id": "a", "code": "GCAUDIT", "path": ["notes"], "local": "a", "incoming": "b"},
                  {"id": "b", "code": "GCOTHER", "path": ["notes"], "local": "c", "incoming": "d"}],
    "media_archive": [{"id": "audit-image"}, {"id": "other-image"}],
    "private_envelope_field": "Do not include in scoped export",
}


def run(browser, origin, width):
    context = browser.new_context(viewport={"width": width, "height": 844})
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(origin)
    result = page.evaluate("""async data => {
        const result=await importSave(JSON.stringify(data),{mode:'replace',dest:'file'});
        UI.tab='field';UI.fieldCache='GCAUDIT';render();return result;
    }""", FIXTURE)
    assert result["ok"], result
    assert page.locator("#card-GCAUDIT .stage .wp").count() == 1
    assert "Original waypoint description" in page.locator("#card-GCAUDIT .stage .wp").inner_text()
    assert page.locator("#card-GCAUDIT .wp").count() == 2
    assert page.get_by_text("Waypoints on the listing (1)", exact=True).count() == 1

    result = page.evaluate("""async () => importSave(JSON.stringify({
        code:'GCAUDIT',waypoints:[{prefix:'01',name:'Stop one',note:'Updated note',stage:'s1'}]
    }),{mode:'merge',dest:'file'})""")
    assert result["ok"], result
    wp = page.evaluate("C('GCAUDIT').waypoints")
    assert len(wp) == 2 and wp[0]["note"] == "Updated note"
    assert wp[0]["custom_waypoint_metadata"]["preserved"] and wp[0]["lat"] == 38.8

    reordered = page.evaluate("""() => {
        const c=C('GCAUDIT'),previous=c.stages;
        const text=stagesToText(previous).split('\\n\\n').reverse().join('\\n\\n');
        c.stages=textToStages(text,previous);remapStageInputs(c.code,previous,c.stages);
        return {ids:c.stages.map(s=>s.id),stage:c.stages[1],saved:prog(c.code).st.s1.in['0']};
    }""")
    assert reordered["ids"] == ["s2", "s1"]
    assert reordered["stage"]["custom_stage_metadata"]["preserved"]
    assert reordered["stage"]["inputs"][0]["id"] == "inputA"
    assert reordered["saved"] == "3"

    scoped = page.evaluate("buildSave('trip:audit-trip')")
    assert [c["code"] for c in scoped["caches"]] == ["GCAUDIT"]
    assert set(scoped["recovery"]) == {"GCAUDIT"}
    assert all(c["code"] == "GCAUDIT" for c in scoped["conflicts"])
    assert [im["id"] for im in scoped["media_archive"]] == ["audit-image"]
    assert "private_envelope_field" not in scoped
    assert page.evaluate("buildSave('all').private_envelope_field") == "Do not include in scoped export"

    # Unsafe identifiers and prototype keys must be rejected without mutating the saved library.
    invalid = page.evaluate("""async () => {
        const before=JSON.stringify(DB.caches);
        const bad=await importSave(JSON.stringify({code:'GC BAD <',name:'Bad'}),{mode:'merge',dest:'file'});
        const unsafe=await importSave('{"code":"GCBAD","__proto__":{}}',{mode:'merge',dest:'file'});
        return !bad.ok&&!unsafe.ok&&before===JSON.stringify(DB.caches);
    }""")
    assert invalid
    assert page.evaluate("safeWebURL('javascript:alert(1)') === ''")

    # Render cache is scoped to a synchronous pass, never shared across edits.
    assert page.evaluate("""() => {
        const p=PR('GCAUDIT');
        p.st.s1.in[0]='3';
        const a=withStageCache(()=>[stageResult('GCAUDIT','s1'),stageResult('GCAUDIT','s1')]);
        p.st.s1.in[0]='4';
        const b=withStageCache(()=>stageResult('GCAUDIT','s1'));
        return a[0]===a[1]&&a[0].M.A===3&&b.M.A===4;
    }""")

    assert page.evaluate("""async () => {
        const blob=new Blob(['test'],{type:'image/png'});
        const original=idb;
        idb=()=>Promise.reject(Error('Simulated IndexedDB failure'));
        let ok;
        try {ok=await imgPut('temporary-image',blob);} finally {idb=original;}
        const inMemory=!!(await imgGet('temporary-image'));
        const notStored=!(await imgGetStored('temporary-image'));
        const stored=await imgPut('audit-image',blob);
        return ok===false&&inMemory&&notStored&&stored===true;
    }""")
    page.evaluate("UI.tab='data';render()")
    page.get_by_role("button", name="Erase everything in this browser").click()
    page.get_by_role("button", name="Tap again to erase everything").click()
    page.wait_for_function("Object.keys(DB.caches).length===0")
    assert page.evaluate("async () => !(await imgGet('audit-image')) && !(await imgGet('temporary-image'))")
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietServer, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH", "/usr/bin/chromium"), args=["--no-sandbox"])
            for width in (390, 1280):
                run(browser, "http://127.0.0.1:" + str(server.server_port), width)
            browser.close()
    finally:
        server.shutdown()
    print("PASS: waypoint preservation, stage identity, scoped export, import validation, render cache and media reset")
