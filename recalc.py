import hashlib
import json
import math
import os
import re
import statistics
import subprocess
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone, timedelta

# 初参加者の内部レート（ABC430 以降は全コンテスト共通で 1200: https://atcoder.jp/posts/1591）
DEFAULT_APERF = 1200.0
# 上限なし（AGC 等）を表すパフォーマンス上限
NO_CAP = 99999

# 設定すると取得した JSON をこのディレクトリにキャッシュする（開発時の再実行用）
CACHE_DIR = os.environ.get("RECALC_CACHE_DIR")


class FetchError(Exception):
    """リトライしても取得できなかった（404 以外の失敗）"""


def _read_cache(cache_path):
    try:
        with open(cache_path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None  # 壊れたキャッシュは無かったことにして取り直す


def _write_cache(cache_path, data):
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = cache_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, cache_path)


def fetch_json_with_retry(url, retries=3, wait_after_request=0.8, use_cache=True):
    """JSON を取得する。404 なら None、それ以外でリトライしても失敗したら FetchError。"""
    cache_path = None
    if CACHE_DIR and use_cache:
        cache_path = os.path.join(CACHE_DIR, hashlib.sha1(url.encode()).hexdigest() + ".json")
        cached = _read_cache(cache_path) if os.path.exists(cache_path) else None
        if cached is not None:
            return cached

    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            })
            with urllib.request.urlopen(req, timeout=30) as res:
                data = json.loads(res.read().decode('utf-8'))
            if cache_path and data:
                try:
                    _write_cache(cache_path, data)
                except OSError as e:
                    print(f"  警告: キャッシュに書き込めません ({cache_path}): {e}", flush=True)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            wait = 2.0 * (attempt + 1)
            print(f"  HTTP {e.code} ({url}) -> {wait}s後にリトライ", flush=True)
            time.sleep(wait)
        except Exception as e:
            wait = 2.0 * (attempt + 1)
            print(f"  通信エラー ({url}): {e} -> {wait}s後にリトライ", flush=True)
            time.sleep(wait)
        finally:
            # 成否にかかわらずリクエストの間隔を空ける
            time.sleep(wait_after_request)
    raise FetchError(url)


def download_contest(cid):
    """results/json の行を返す。まだレート更新されていない（404/空）なら []。

    standings/json には OldRating / Performance / NewRating / ContestType が無く、
    Competitions もコンテスト前の値になるため、フォールバック先には使わない。
    """
    data = fetch_json_with_retry(f"https://atcoder.jp/contests/{cid}/results/json")
    return data if isinstance(data, list) else []


def download_aperfs(cid):
    """ac-predictor が公開しているコンテスト開始時点の APerf（無い/壊れている場合は空）"""
    try:
        data = fetch_json_with_retry(f"https://data.ac-predictor.com/aperfs/{cid}.json")
    except FetchError:
        print(f"  {cid}: ac-predictor の APerf を取得できず（推定値で代用）", flush=True)
        return {}
    if not isinstance(data, dict):
        return {}
    return {u: float(a) for u, a in data.items()
            if isinstance(a, (int, float)) and math.isfinite(a)}


def perf_cap_from_rate_change(rate_change):
    """kenkoooo の rate_change（例: ' ~ 1999', '1200 ~ 2799', '2000 ~'）からパフォーマンス上限を求める。
    公式の上限は Rated 範囲の上限 + 401（範囲上限が無い/4000 以上なら上限なし）。"""
    s = (rate_change or "").replace("～", "~").strip()
    if "~" not in s:
        return NO_CAP
    m = re.match(r"\s*(\d+)", s.split("~", 1)[1])
    if not m:
        if s.split("~", 1)[1].strip():
            print(f"  警告: rate_change '{rate_change}' の上限を解釈できないため上限なしとして扱います", flush=True)
        return NO_CAP
    upper = int(m.group(1))
    if upper >= 4000:
        return NO_CAP
    return upper + 401


def f_correction(n):
    num_f = (0.81 * (1.0 - (0.81 ** n))) / 0.19
    den_f = (0.9 * (1.0 - (0.9 ** n))) / 0.10
    f_inf = math.sqrt(0.81 / 0.19) / 9.0
    return (math.sqrt(num_f) / den_f - f_inf) / (math.sqrt(0.81) / 0.9 - f_inf) * 1200.0


def unpositivize_rating(rating):
    if rating >= 400:
        return float(rating)
    return 400.0 + 400.0 * math.log(max(rating, 1) / 400.0)


def estimate_k_fallback(old_rating, first_perf, new_rating_after_first):
    """Competitions が使えない場合の参加回数 k の推定。
    最初のコンテストの (OldRating, Performance, NewRating) に最も合う k を総当たりで探す。"""
    raw_old = unpositivize_rating(old_rating)
    best_k, best_diff = 15, 1e9
    for k in range(1, 35):
        r_den = 9.0 * (1.0 - (0.9 ** k))
        r_num = (2.0 ** ((raw_old + f_correction(k)) / 800.0)) * r_den
        next_r_num = 0.9 * (r_num + (2.0 ** (first_perf / 800.0)))
        next_r_den = 0.9 * (r_den + 1.0)
        sim_raw = 800.0 * math.log2(next_r_num / next_r_den) - f_correction(k + 1)
        if sim_raw < 400.0:
            sim_raw = 400.0 * math.exp((sim_raw - 400.0) / 400.0)
        diff = abs(round(sim_raw) - new_rating_after_first)
        if diff < best_diff:
            best_diff, best_k = diff, k
            if diff == 0:
                break
    return best_k


def k_bucket(k):
    if k <= 10:
        return k
    for hi in (15, 20, 30, 50):
        if k <= hi:
            return hi
    return 999


def build_initial_states(first_seen, appearances, competitions, aperfs_by_contest):
    """各ユーザーの ABC430 以降最初の出場直前の状態 (count, rate_num, rate_den, aperf_num) を作る。

    - k（それまでの Rated 参加回数）は Competitions − 期間内の出場回数 で求める。
    - rate_num / rate_den は旧レートと k から厳密に復元できる。
    - APerf は ac-predictor の値を優先し、無い場合は
      「内部レート + f(k) + 残差補正」で推定する（ac-predictor-temporary-fix と同じ方針）。
      残差補正は、APerf が分かっているユーザーの (真の APerf − 内部レート − f(k)) の中央値。
    """
    base = {}
    k_source = defaultdict(int)
    for uid, (cid, old_r, first_perf, new_r) in first_seen.items():
        if old_r <= 0:
            continue
        comp = competitions.get(uid)
        k = comp - appearances[uid] if comp is not None else None
        if k is not None and k >= 1:
            k_source["competitions"] += 1
        else:
            k = estimate_k_fallback(old_r, first_perf, new_r)
            k_source["fallback"] += 1
        base[uid] = (k, unpositivize_rating(old_r) + f_correction(k), old_r, cid)

    # 残差補正テーブル
    by_2d, by_k, all_res = defaultdict(list), defaultdict(list), []
    for uid, (k, est, old_r, cid) in base.items():
        true_aperf = aperfs_by_contest.get(cid, {}).get(uid)
        if true_aperf is None:
            continue
        res = true_aperf - est
        by_2d[(k_bucket(k), min(old_r // 400, 7))].append(res)
        by_k[k_bucket(k)].append(res)
        all_res.append(res)
    global_med = statistics.median(all_res) if all_res else 0.0

    def residual(k, old_r):
        v = by_2d.get((k_bucket(k), min(old_r // 400, 7)), [])
        if len(v) >= 30:
            return statistics.median(v)
        v = by_k.get(k_bucket(k), [])
        if len(v) >= 30:
            return statistics.median(v)
        return global_med

    states = {}
    n_known = 0
    for uid, (k, est, old_r, cid) in base.items():
        rate_den = 9.0 * (1.0 - (0.9 ** k))
        rate_num = rate_den * (2.0 ** (est / 800.0))
        aperf = aperfs_by_contest.get(cid, {}).get(uid)
        if aperf is None:
            aperf = est + residual(k, old_r)
        else:
            n_known += 1
        states[uid] = (k, rate_num, rate_den, aperf * rate_den)

    print(f"初期状態: 経験者 {len(base)}人 (APerf: ac-predictor {n_known}人 / 推定 {len(base) - n_known}人, "
          f"残差中央値 {global_med:+.1f}) k算出: {dict(k_source)}", flush=True)
    return states


def get_contest_params(cid, rate_change, rows):
    """
    コンテスト種別・rate_change・実データから
    (default_aperf, perf_cap, rated_min, rated_max) を厳密に決定する
    """
    cid_low = cid.lower()
    rc = str(rate_change or "").strip()

    # ABC: Rated ~ 1999, カンストパフォ 2400
    if cid_low.startswith("abc"):
        return 1200.0, 2400, 0, 1999

    # AGC: Rated All (または 2000 ~), カンストなし
    if cid_low.startswith("agc"):
        return 2000.0, 9999, 0, 9999

    # rate_change から下限・上限をパース (例: "1600 ~ 3199", "1600 ~ 3200", "~ 2799")
    nums = [int(x) for x in re.findall(r"\d+", rc)]
    if cid_low.startswith("arc"):
        if rc.startswith("1600") or (len(nums) == 2 and nums[0] >= 1600):
            # ARC++ (Div.1): 1600 ~ 3200 が Rated
            r_max = nums[1] if len(nums) >= 2 else 3200
            cap = 3600 if r_max >= 3199 else r_max + 400
            return 2000.0, cap, 1600, r_max
        elif len(nums) == 2:
            r_min, r_max = nums[0], nums[1]
            cap = ((r_max + 1) // 400) * 400 + 400 if r_max % 100 == 99 else r_max + 400
            return (1600.0 if r_max >= 2400 else 1200.0), cap, r_min, r_max
        elif len(nums) == 1:
            r_max = nums[0]
            cap = ((r_max + 1) // 400) * 400 + 400 if r_max % 100 == 99 else r_max + 400
            return 1600.0, cap, 0, r_max
        else:
            # 実データの最大パフォーマンスからカンストを推定
            max_p = max((r.get("Performance", 0) for r in rows), default=3200)
            cap = 3600 if max_p > 3200 else (3200 if max_p > 2800 else 2800)
            return 1600.0, cap, 0, cap - 400

    # その他企業コン等
    if rc == "All":
        return 2000.0, 9999, 0, 9999
    if len(nums) >= 1:
        r_max = nums[-1]
        r_min = nums[0] if len(nums) >= 2 else 0
        cap = ((r_max + 1) // 400) * 400 + 400 if r_max % 100 == 99 else r_max + 400
        return 1200.0, cap, r_min, r_max
    return 1200.0, 2400, 0, 1999

def main():
    t0 = time.time()
    print("C++コンパイル中...", flush=True)
    subprocess.run(["g++", "-O3", "recalc.cpp", "-o", "recalc_bin"], check=True)

    print("コンテスト一覧を取得中...", flush=True)
    contests = fetch_json_with_retry("https://kenkoooo.com/atcoder/resources/contests.json", use_cache=False)
    if not isinstance(contests, list):
        raise RuntimeError("kenkoooo のコンテスト一覧（contests.json）を取得できませんでした")
    abc430 = next((c for c in contests if c["id"] == "abc430"), None)
    start_epoch = abc430["start_epoch_second"] if abc430 else 1760000000
    now_epoch = int(time.time())

    # Rated のコンテストをすべて候補にする（ヒューリスティックは results の ContestType で除外）
    target_contests = [
        c for c in contests
        if c["start_epoch_second"] >= start_epoch
        and c["rate_change"] != "-"
        and not c["id"].startswith("ahc")
    ]
    target_contests.sort(key=lambda x: x["start_epoch_second"])
    print(f"候補コンテスト数: {len(target_contests)}件", flush=True)

    # 取得に失敗したコンテストがあると、その参加者の k（= Competitions − 出場回数）がずれるため、
    # download_contest が FetchError を投げたらそのまま異常終了させる（壊れたデータを出さない）。
    # results が 404/空 のコンテストは「まだレート更新されていない」ので Competitions にも
    # 含まれておらず、スキップしても k と矛盾しない。
    results = []
    for c in candidate_contests:
        cid = c["id"]
        rows = download_contest(cid)
        if rows and any(r.get("ContestType", 0) != 0 for r in rows):
            print(f"  {cid}: アルゴリズム以外のコンテストのため除外", flush=True)
        elif rows:
            results.append((cid, c["rate_change"], rows))
        else:
            skipped.append(cid)
        if i % 10 == 0 or i == len(target_contests):
            print(f"進捗: {i}/{len(target_contests)}件 (成功: {len(results)}件, スキップ: {len(skipped)}件) [{time.time() - t0:.1f}s]", flush=True)

    if skipped:
        print(f"results 未公開のためスキップ: {', '.join(skipped)}", flush=True)

    # Rated 参加者を抽出（退会ユーザーは results/json から行ごと消えている）
    contest_rows = []
    first_seen = {}
    appearances = defaultdict(int)
    competitions = {}
    for cid, rate_change, rows in results:
        alive = [
            r for r in rows
            if r["UserScreenName"] not in excluded_uids
            and r_min <= r.get("OldRating", 0) <= r_max
        ]
        if not alive:
            continue
        rank_key = "Place" if "Place" in alive[0] else "Rank"
        alive.sort(key=lambda x: x[rank_key])
        contest_rows.append((cid, rate_change, rank_key, alive))
        for r in alive:
            uid = r["UserScreenName"]
            appearances[uid] += 1
            if uid not in first_seen:
                first_seen[uid] = (cid, r.get("OldRating", 0), r.get("Performance", 0),
                                   r.get("NewRating", r.get("Rating", 0)))
            if "Competitions" in r:
                competitions[uid] = r["Competitions"]

    # 各ユーザーが初登場したコンテストの APerf を ac-predictor から取得
    need = sorted({v[0] for v in first_seen.values() if v[1] > 0})
    print(f"ac-predictor の APerf を取得中（{len(need)}件）...", flush=True)
    aperfs_by_contest = {cid: download_aperfs(cid) for cid in need}
    missing = [cid for cid, a in aperfs_by_contest.items() if not a]
    if missing:
        print(f"  APerf データなし: {', '.join(missing)}", flush=True)

    init_states = build_initial_states(first_seen, appearances, competitions, aperfs_by_contest)

    user_to_idx = {}
    contest_blocks = []
    for cid, rate_change, rank_key, alive in contest_rows:
        cap = perf_cap_from_rate_change(rate_change)
        lines = [f"{cid.upper()} {DEFAULT_APERF} {cap} {len(alive)}"]
        for r in alive:
            uid = r["UserScreenName"]
            if uid not in user_to_idx:
                user_to_idx[uid] = len(user_to_idx)
            lines.append(f"{user_to_idx[uid]} {r[rank_key]} {r.get('Performance', 0)} "
                         f"{r.get('NewRating', r.get('Rating', 0))}")
        contest_blocks.append("\n".join(lines))

    header = [f"{len(user_to_idx)} {len(contest_blocks)}"]
    users_part = []
    for uid in user_to_idx:
        st = init_states.get(uid, (0, 0.0, 0.0, 0.0))
        users_part.append(f"{uid} {st[0]} {st[1]:.10f} {st[2]:.10f} {st[3]:.10f}")
    cpp_input = "\n".join(header + users_part + contest_blocks) + "\n"

    print(f"C++計算実行中（ユーザー数: {len(user_to_idx)}人 / コンテスト数: {len(contest_blocks)}件）...", flush=True)
    proc = subprocess.run(
        ["./recalc_bin"],
        input=cpp_input.encode("utf-8"),
        capture_output=True,
        check=True
    )

    cpp_json = json.loads(proc.stdout.decode("utf-8"))
    jst = timezone(timedelta(hours=9))
    cpp_json["updated_at"] = datetime.now(jst).strftime("%Y-%m-%d %H:%M JST")

    with open("recalc_data.json", "w", encoding="utf-8") as f:
        json.dump(cpp_json, f, ensure_ascii=False, separators=(",", ":"))

    print(f"全処理完了！ [{time.time() - t0:.1f}s]", flush=True)


if __name__ == "__main__":
    main()
