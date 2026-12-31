"""Capture real 1280 × 800 screenshots with an offline, temporary Chromium profile.

Run after building the ZIP. Uses only fictional watch records and the catalog
bundled with the extension. It never opens an outside link or uploads files.
"""

from __future__ import annotations

import argparse
import shutil
import tempfile
import zipfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

if __package__:
    from .check_extension import audit_zip
else:
    from check_extension import audit_zip

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "dist" / "spoiler-lock-extension.zip"
VIEWPORT = {"width": 1280, "height": 800}
CLOCK = "2027-01-13T10:00:00Z"
SEED = """async iso => {
  const now = Date.parse(iso);
  const ep = (number,at,id,done=false)=>({number,at,peak:at,path:"/bangumi/play/ep"+id,done});
  const entries = [
    ["星轨列车",12,[ep(1,1400,101,true),ep(2,529,102)]],
    ["岛上的邮局",12,[ep(1,1370,201,true)]],
    ["夏日侦探社",10,[ep(1,1250,301,true),ep(2,789,302)]],
    ["雨港电台",13,[ep(1,150,401)]],
    ["潮汐来信",2,[ep(1,90,4320,true),ep(2,42,4321)]]
  ];
  const watchList = entries.map(([title,total,episodes],i)=>({
    key:i===4?"pack:tide_letters":"ss:"+(114+i),title,active:true,policy:"",total,episodes,latest:episodes.at(-1).number
  }));
  WatchShelf.validate(watchList);
  const key = i=>watchList[i].key;
  const watchUpdates = {
    [key(0)]:{confirmed:[1,2,3,4]},
    [key(1)]:{nextLink:{from:"/bangumi/play/ep201",number:2,path:"/bangumi/play/ep202",seen:now-600000}}
  };
  for (const [i,seconds] of [[0,1400],[2,1335],[3,1350],[4,90]]) {
    const {number,path} = watchList[i].episodes.at(-1);
    watchUpdates[key(i)] = {...watchUpdates[key(i)],lengths:[{number,path,seconds}]};
  }
  const plan = (time,days,exceptions={})=>WatchPlanner.plan({
    time,days,lead:0,notify:false,start:"2027-01-01",end:"2027-03-31",exceptions},now);
  const watchPlans = {
    [key(0)]:plan("20:00",[2],{"2027-01-12":{day:"2027-01-13",time:"20:30"}}),
    [key(1)]:plan("21:00",[6]),[key(2)]:plan("21:30",[3]),[key(3)]:plan("19:00",[5])
  };
  const watchMoments = {
    [key(4)]:[{number:2,at:17,text:"岚舟说信是从旧灯塔寄来的。记得留意灯塔。"}]
  };
  await chrome.storage.local.set({watchList,watchPlans,watchUpdates,watchMoments,guideSeen:true,
    seasonPreferences:{days:[5],genres:["奇幻","冒险"],votes:{}},
    watchActivity:{"2027-01-05":{[key(4)]:140}}});
}"""


def capture(out: Path) -> None:
    version = audit_zip(ARCHIVE)
    with tempfile.TemporaryDirectory(prefix="spoiler-lock-capture-") as scratch:
        temp = Path(scratch)
        folder = temp / "unpacked"
        with zipfile.ZipFile(ARCHIVE) as archive:
            archive.extractall(folder)
        errors, network, shots = [], [], []
        with sync_playwright() as pw, pw.chromium.launch_persistent_context(
            str(temp / "profile"), channel="chromium", headless=True, offline=True,
            timezone_id="Asia/Shanghai", locale="zh-CN", viewport=VIEWPORT, device_scale_factor=1,
            args=[f"--disable-extensions-except={folder}", f"--load-extension={folder}"],
        ) as context:
            context.set_default_timeout(10000)
            context.on("request", lambda r: network.append(r.url) if r.url.startswith(("http:", "https:")) else None)
            context.on("page", lambda page: page.on("pageerror", lambda e: errors.append(str(e))))
            worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
            origin = worker.url.rsplit("/", 1)[0] + "/"
            worker.evaluate(SEED, CLOCK)
            page = context.new_page()
            page.clock.set_fixed_time(CLOCK)
            page.goto(origin + "shelf.html")

            def shoot(name: str) -> None:
                page.mouse.move(0, 0)
                page.evaluate("window.scrollTo(0,0)")
                page.evaluate("document.fonts.ready")
                if not page.url.startswith(origin) or page.evaluate("document.documentElement.scrollWidth > innerWidth"):
                    raise RuntimeError(f"{name} 页面来源或宽度异常")
                image = temp / (name + ".png")
                page.screenshot(path=image, animations="disabled")
                shots.append(image)

            expect(page.locator("#headline")).to_contain_text("星轨列车")
            shoot("01-resume")
            page.goto(origin + "shelf.html#assistant")
            page.select_option("#assistantWork", "pack:tide_letters")
            expect(page.locator("#assistantPicks strong")).to_have_count(3)
            expect(page.locator("#momentFeed p")).to_have_count(1)
            expect(page.locator("#recapView")).to_be_visible()
            shoot("02-assistant")
            page.goto(origin + "shelf.html#calendar")
            expect(page.locator("#nextSlotTime")).to_contain_text("20:30")
            page.click("#nextSlot")
            expect(page.locator("#agendaTitle")).to_contain_text("当日排期")
            shoot("03-calendar")
            page.goto(origin + "shelf.html#season")
            expect(page.locator("#seasonLabel")).to_have_text("2027 年 冬季")
            expect(page.locator(".seasonCard").first).to_be_visible()
            shoot("04-season")
            page.goto(origin + "tour.html")
            expect(page.locator("#demo")).to_be_visible()
            page.click("#jump")
            expect(page.locator("#return")).to_be_visible()
            page.click("#move")
            expect(page.locator("#thisWeek")).to_contain_text("周六")
            shoot("05-tour")
            page.goto(origin + "shelf.html#queue")
            page.click('#timeBudget [data-minutes="15"]')
            expect(page.locator("#resumeList")).to_contain_text("夏日侦探社")
            shoot("06-queue")
        if network or errors:
            raise RuntimeError(f"发现 {len(network)} 个外部请求或页面错误 {errors}")
        out.mkdir(parents=True, exist_ok=True)
        for image in shots:
            shutil.copyfile(image, out / image.name)
        print(f"v{version} · {len(shots)} 张 1280 × 800 截图 · 断网 · {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "assets" / "store")
    capture(parser.parse_args().output)
