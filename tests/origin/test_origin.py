"""Origin agent black-box tests (contract: docs/backend-spec.md §7 + the origin task description)."""
import subprocess
import tempfile
import time

import httpx

from conftest import ORIGIN_URL, RETENTION_S, TOL, media_seq, now, report_times, segments, sql


def _ends_on_time(b, tol=TOL):
    end = b["watcher"].endlist_at()
    assert end is not None, f"no #EXT-X-ENDLIST seen for broadcast {b['id']}"
    assert b["ends"] - tol <= end <= b["ends"] + tol, f"ENDLIST at {end - b['ends']:+.1f}s vs ends_at"


def _finished_on_time(b, late_ok=TOL):
    started, finished = b["reported"]
    assert started is not None, "started_at never reported"
    assert finished is not None, "finished_at never reported"
    assert b["ends"] - TOL <= finished <= b["ends"] + late_ok, f"finished_at {finished - b['ends']:+.1f}s vs ends_at"


def test_healthz():
    r = httpx.get(f"{ORIGIN_URL}/healthz", timeout=5)
    assert r.status_code == 200


# ---------------------------------------------------------------- basic phase

def test_video_cached_before_start(basic):
    ex = basic["extra"]
    assert ex["video_size"] in ex["cache_sizes"], f"clip not in CACHE_DIR 2 s before starts_at: {ex['cache_sizes']}"


def test_no_playlist_before_start_and_appears_promptly(basic):
    a = basic["A"]
    first = a["watcher"].first_playlist()
    assert first is not None, "playlist never appeared"
    assert first >= a["starts"] - 0.5, f"playlist served {a['starts'] - first:.1f}s before starts_at"
    assert first <= a["starts"] + 6, f"playlist appeared {first - a['starts']:.1f}s after starts_at"


def test_playlist_shape(basic):
    a = basic["A"]
    bodies = [b for _, b in a["watcher"].ok]
    assert bodies
    for b in bodies:
        assert "#EXT-X-TARGETDURATION:2" in b, b
        assert len(segments(b)) <= 6, b
    seqs = [media_seq(b) for b in bodies]
    assert seqs == sorted(seqs), f"media sequence went backwards: {seqs}"
    assert max(seqs) > 0, "live window never slid (old segments not dropped from the list)"


def test_segment_decodes(basic):
    probe = basic["A"]["watcher"].segment_probe
    assert probe and probe[0] == 200, probe and probe[0]
    with tempfile.NamedTemporaryFile(suffix=".ts") as f:
        f.write(probe[1])
        f.flush()
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name",
                              "-of", "csv=p=0", f.name], capture_output=True, text=True)
    codecs = set(out.stdout.split())
    assert {"h264", "aac"} <= codecs, (out.stdout, out.stderr)


def test_endlist_and_reports_on_time(basic):
    a = basic["A"]
    _ends_on_time(a)
    _finished_on_time(a)
    assert abs(a["reported"][0] - a["starts"]) <= TOL + 2, "started_at far from starts_at"


def test_old_segments_deleted(basic):
    a = basic["A"]
    assert a["watcher"].first_segment
    r = httpx.get(f"{ORIGIN_URL}/live/{a['id']}/{a['watcher'].first_segment}", timeout=5)
    # either deleted by ffmpeg (delete_segments) or the whole dir already cleaned up
    assert r.status_code == 404


def test_late_join_ends_on_time(basic):
    b = basic["B"]
    first = b["watcher"].first_playlist()
    assert first is not None and first <= b["base"] + 6, "late broadcast not started promptly"
    _ends_on_time(b)
    _finished_on_time(b)


def test_past_end_never_started(basic):
    c = basic["C"]
    assert c["watcher"].first_playlist() is None, "broadcast that already ended was started"
    assert c["reported"] == (None, None)


def test_edge_signed_url(basic):
    e = basic["extra"]["edge"]
    assert e["good"] == 200 and "#EXTM3U" in e["good_body"], e
    assert e["segment"] == 200, e


def test_edge_signs_segment_lines(basic):
    e = basic["extra"]["edge"]
    seg_lines = [l for l in e["good_body"].splitlines() if l and not l.startswith("#")]
    assert seg_lines and all("md5=" in l and "expires=" in l for l in seg_lines), seg_lines
    assert e["relative"] == 200, e


def test_edge_rejects_bad_signatures(basic):
    e = basic["extra"]["edge"]
    assert e["unsigned"] == 403
    assert e["bad_md5"] == 403
    assert e["other_bid"] == 403
    assert e["expired"] == 410


def test_cleanup_after_retention(basic):
    a = basic["A"]
    end = a["watcher"].endlist_at() or a["ends"]
    deadline = end + RETENTION_S + 10
    gone_at = None
    while now() < deadline:
        r = httpx.get(f"{ORIGIN_URL}/live/{a['id']}/index.m3u8", timeout=3)
        if r.status_code == 404:
            gone_at = now()
            break
        import time
        time.sleep(0.5)
    assert gone_at is not None, f"/live/{a['id']}/ still served {RETENTION_S + 10}s after finish"
    assert gone_at >= end + RETENTION_S - 3, f"removed after {gone_at - end:.1f}s, before HLS_RETENTION_S"


# ---------------------------------------------------------------- other phases

def test_three_concurrent(concurrent3):
    for n in "XYZ":
        b = concurrent3[n]
        assert b["watcher"].first_playlist() is not None, f"{n} never started"
        _ends_on_time(b)
        _finished_on_time(b)


def test_bad_video_does_not_block_others(bad_and_kill):
    for n in "MR":
        assert bad_and_kill[n]["reported"][0] is None, f"{n} ({bad_and_kill[n]['video']} video) reported started"
    k = bad_and_kill["K"]
    first = k["watcher"].first_playlist()
    assert first is not None and first <= k["starts"] + 6, "good broadcast delayed by bad ones"


def _interrupted_at(bid, wait_s=10):
    """interrupted_at (epoch float or None) from the DB, polling briefly (v2 §15.1)."""
    deadline = time.time() + wait_s
    while True:
        out = sql(f"select coalesce(extract(epoch from interrupted_at)::text,'') from broadcasts where id={int(bid)}")
        if out or time.time() >= deadline:
            return float(out) if out else None
        time.sleep(1)


def test_bad_video_reports_interrupted_not_finished(bad_and_kill):
    """v2 §15.1: giving up on a missing/corrupt video before ends_at calls /interrupted instead of /finished."""
    for n in "MR":
        b = bad_and_kill[n]
        it = _interrupted_at(b["id"])
        assert it is not None, f"{n} ({b['video']} video) never reported interrupted"
        assert it < b["ends"], f"{n} interrupted_at {it - b['ends']:+.1f}s vs ends_at"
        assert report_times(b["id"])[1] is None, f"{n} ({b['video']} video) reported finished as well"


def test_good_runs_not_interrupted(bad_and_kill):
    """A broadcast that runs to its end (even after an ffmpeg restart) keeps calling finished, never interrupted."""
    k = bad_and_kill["K"]
    assert _interrupted_at(k["id"], wait_s=0) is None
    assert report_times(k["id"])[1] is not None


def test_ffmpeg_killed_restarts_and_ends_on_time(bad_and_kill):
    k = bad_and_kill["K"]
    assert "killed" in k.get("kill", ""), f"could not find ffmpeg for broadcast {k['id']}"
    _ends_on_time(k)
    _finished_on_time(k)
    # playlist kept being served after the kill (gap ≤ 6 s)
    ts_ok = [t for t, _ in k["watcher"].ok]
    gaps = [b - a for a, b in zip(ts_ok, ts_ok[1:])]
    assert max(gaps) <= 6, f"playlist unavailable for {max(gaps):.1f}s after ffmpeg kill"


def test_media_sequence_monotonic_across_ffmpeg_restart(bad_and_kill):
    seqs = [media_seq(b) for _, b in bad_and_kill["K"]["watcher"].ok]
    assert seqs == sorted(seqs), f"media sequence went backwards after restart: {seqs}"


def test_container_restart_recovers(restarted):
    s = restarted["S"]
    assert s["watcher"].first_playlist() is not None
    _ends_on_time(s)
    _finished_on_time(s)


def test_api_outage(api_down):
    p, q = api_down["P"], api_down["Q"]
    # streaming does not depend on the api once the broadcast is known
    _ends_on_time(p)
    _ends_on_time(q)
    # reports are delivered once the api is back (outage ended at base + 26 s)
    for b in (p, q):
        started, finished = b["reported"]
        assert started is not None and finished is not None, f"{b['id']} reports lost: {b['reported']}"
