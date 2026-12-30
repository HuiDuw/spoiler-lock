"""Interruption, delayed resume and two-player bookmark races."""

from test_player_link import open_player


KEY = "pack:madoka_magica"


def set_up(worker, open_page):
    worker.evaluate("""() => chrome.storage.local.set({watchList:[{
      key:'pack:madoka_magica',title:'魔法少女小圆',active:true,total:12,policy:'',latest:5,
      priorDone:[1,2,3,4],episodes:[{number:5,at:529,peak:551,done:false,path:'/bangumi/play/ep4321'}]
    }]})""")
    return open_page()


def playback(player, at, *events):
    player.evaluate("""([at,events]) => {
      const video = document.querySelector('video');
      video.currentTime=at;
      for(const type of events) (type==='pagehide'?window:video).dispatchEvent(new Event(type));
    }""", [at, list(events)])


def current(worker):
    # Wait for any already-issued player writes to leave the storage lock.
    return worker.evaluate("""() => navigator.locks.request('spoilerlock-watchlist',
      async () => (await chrome.storage.local.get('watchList')).watchList[0])""")


def test_player_loaded_at_zero_preserves_progress_and_offers_choice(center):
    expect, worker, open_page = center
    home = set_up(worker, open_page)
    player = open_player(home.context)
    expect(player.locator("#sl-resume")).to_have_text("跳到 8:49")
    player.click("#sl-close")
    playback(player, 0, "playing", "pause")
    expect(player.locator("#sl-bookmark")).to_be_visible(timeout=2000)
    expect(player.locator("#sl-bookmark-jump")).to_contain_text("8:49")
    for width in [320, 390, 640, 1280]:
        player.set_viewport_size({"width": width, "height": 680})
        assert player.locator("#sl-bookmark").evaluate("""el=>el.scrollWidth<=el.clientWidth &&
            el.getBoundingClientRect().left>=0 && el.getBoundingClientRect().right<=innerWidth""")
    assert current(worker)["episodes"][0]["at"] == 529
    player.click("#sl-bookmark-jump")
    assert player.evaluate("document.querySelector('video').currentTime") == 529
    expect(player.locator("#sl-bookmark")).to_be_hidden()
    playback(player, 535, "playing", "pause")
    expect(home.locator("#detail")).to_contain_text("8:55")
    # A deliberate rewind during an established session still records accurately.
    playback(player, 535, "playing")
    playback(player, 320, "seeking", "playing", "pause")
    expect(home.locator("#detail")).to_contain_text("5:20")
    assert current(worker)["episodes"][0]["peak"] == 551


def test_a_stale_tab_cannot_overwrite_a_newer_position_on_close(center):
    expect, worker, open_page = center
    home = set_up(worker, open_page)
    older = open_player(home.context)
    expect(older.locator("#sl-resume")).to_contain_text("8:49")
    playback(older, 534, "playing")
    newer = open_player(home.context)
    expect(newer.locator("#sl-resume")).to_contain_text("8:49")
    playback(newer, 784, "playing", "pause")
    expect(older.locator("#sl-resume")).to_contain_text("13:04")
    playback(older, 539, "pause", "pagehide")
    expect(older.locator("#sl-watch-note")).to_contain_text("已变化", timeout=2500)
    assert current(worker)["episodes"][0]["at"] == 784
    older.bring_to_front()
    older.click("#sl-follow")
    expect(home.locator("#detail")).to_contain_text("8:59")
    assert current(worker)["episodes"][0]["peak"] == 784


def test_explicit_restart_and_delayed_link_never_unlock_a_different_episode(center):
    expect, worker, open_page = center
    home = set_up(worker, open_page)
    player = open_player(home.context)
    expect(player.locator("#sl-resume")).to_contain_text("8:49")
    player.click("#sl-close")
    playback(player, 1, "playing")
    expect(player.locator("#sl-bookmark")).to_be_visible(timeout=2000)
    # Bilibili eventually applies its t parameter.
    playback(player, 529, "seeking", "playing")
    expect(player.locator("#sl-bookmark")).to_be_hidden()
    playback(player, 560, "pause")
    expect(home.locator("#detail")).to_contain_text("9:20")
    playback(player, 2, "playing", "pause")
    expect(player.locator("#sl-bookmark")).to_be_visible()
    player.click("#sl-bookmark-start")
    expect(home.locator("#detail")).to_contain_text("0:02")
    saved = current(worker)
    assert saved["priorDone"] == [1, 2, 3, 4]
    assert saved["episodes"][0] == {"number": 5, "done": False, "at": 2,
                                    "peak": 560, "path": "/bangumi/play/ep4321"}
