#!/usr/bin/env python3
"""Wikidata から「経済学者（Q188094）およびその下位職業」を持ち、
日本語版 Wikipedia に記事がある人物の一覧を取得して JSON に保存する。

標準ライブラリのみで動作する（依存パッケージ不要）。

使い方:
    python3 scripts/fetch_economists.py [--output data/economists.json]

環境変数:
    WDQS_USER_AGENT  Wikidata Query Service に送る User-Agent（連絡先付きが推奨）
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# SPARQL エンドポイント。先頭から順に試し、レート制限・タイムアウトで失敗したら次へ。
#   1. 公式 Wikidata Query Service（最新だが混雑時は 1 分 1 件などの制限がかかる）
#   2. QLever による Wikidata ミラー（高速。数日程度の更新遅れがあり得る）
ENDPOINTS = {
    "wdqs": "https://query.wikidata.org/sparql",
    "qlever": "https://qlever.cs.uni-freiburg.de/api/wikidata",
}
ENDPOINT_ORDER = ["wdqs", "qlever"]
PREFIXES = """PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX schema: <http://schema.org/>
"""
ROOT_OCCUPATION = "Q188094"  # 経済学者

# --- 下位職業の絞り込み ---------------------------------------------------
# P279* で辿れる下位職業には「経営理論家」「会計学者」「品質管理の専門家」など
# 経済学者とは言いにくいものも混ざる。ja/en ラベルが次の正規表現に一致する職業だけを
# 「経済学者」とみなす（例: 労働経済学者, 主席エコノミスト, chief economist, 経済学教授）。
INCLUDE_LABEL_RE = re.compile(r"経済学|エコノミスト|economist", re.IGNORECASE)
# ラベルが ja/en に無いなどで正規表現に掛からないが含めたい職業
EXTRA_INCLUDE = {
    "Q1227195",   # Volkswirt / Master's Degree in Economics（独語圏の「経済学者」資格）
    "Q17488363",  # 経済史家
    "Q84318954",  # game theorist（ゲーム理論家）
    "Q106645013", # organizational theorist（組織理論家）
    "Q106678357", # corporate finance theorist（企業金融理論家）
    "Q3296111",   # Marxist historian（マルクス主義歴史家）
    "Q11301073",  # ケインジアン
    "Q96945532",  # 経済社会学者
    "Q112084867", # econophysicist（経済物理学者）
}
# 正規表現に一致しても外したい職業
EXTRA_EXCLUDE: set[str] = set()
JAWIKI = "https://ja.wikipedia.org/"
DEFAULT_UA = "RandomEconomistRedirect/1.0 (+https://github.com/OWNER/REPO)"
USER_AGENT = os.environ.get("WDQS_USER_AGENT", DEFAULT_UA)

HTTP_TIMEOUT = 300          # 1 リクエストあたりの最大待ち時間（秒）
MAX_ATTEMPTS = 4            # 1 エンドポイントあたりの 429 / 5xx の再試行回数
MAX_BACKOFF = 180           # 再試行間隔の上限（秒）
MIN_COUNT = 1000            # これ未満なら異常とみなして保存しない
MIN_RATIO_TO_PREVIOUS = 0.8 # 前回件数の 8 割未満なら保存しない


class SparqlTimeout(Exception):
    """WDQS 側のクエリタイムアウト（分割で回避できる可能性がある）。"""


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(dt.UTC).strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


class SparqlUnavailable(Exception):
    """レート制限・通信エラーなどでそのエンドポイントが使えなかった。"""


def _sparql_once(endpoint: str, query: str) -> list[dict]:
    """単一エンドポイントに対して SPARQL を実行する。429/5xx は待って再試行する。"""
    url = endpoint + "?" + urllib.parse.urlencode({"query": PREFIXES + query, "format": "json"})
    headers = {"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"}
    backoff = 10
    for attempt in range(1, MAX_ATTEMPTS + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                raw = resp.read()
            try:
                return json.loads(raw)["results"]["bindings"]
            except (json.JSONDecodeError, KeyError) as e:
                # WDQS はタイムアウト時に HTTP 200 のまま途中で切れた JSON を返すことがある
                raise SparqlTimeout(f"truncated response ({len(raw)} bytes)") from e
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 500 and "TimeoutException" in body:
                raise SparqlTimeout(body[:200]) from e
            if e.code in (429, 500, 502, 503, 504) and attempt < MAX_ATTEMPTS:
                retry_after = e.headers.get("Retry-After")
                wait = int(retry_after) if retry_after and retry_after.isdigit() else backoff
                wait = min(max(wait, 1), MAX_BACKOFF)
                log(f"HTTP {e.code} ({body.strip()[:80]!r}); {wait}s 待って再試行 ({attempt}/{MAX_ATTEMPTS})")
                time.sleep(wait)
                backoff = min(backoff * 2, MAX_BACKOFF)
                continue
            raise SparqlUnavailable(f"HTTP {e.code}: {body.strip()[:120]}") from e
        except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
            if attempt < MAX_ATTEMPTS:
                log(f"通信エラー {e!r}; {backoff}s 待って再試行 ({attempt}/{MAX_ATTEMPTS})")
                time.sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF)
                continue
            raise SparqlUnavailable(repr(e)) from e
    raise SparqlUnavailable("retries exhausted")


def sparql(query: str) -> list[dict]:
    """ENDPOINT_ORDER の順にエンドポイントを試す。

    すべてのエンドポイントでタイムアウトした場合のみ SparqlTimeout を投げる
    （呼び出し側はクエリを分割して再試行できる）。
    """
    timeouts: list[str] = []
    for name in ENDPOINT_ORDER:
        endpoint = ENDPOINTS[name]
        try:
            return _sparql_once(endpoint, query)
        except SparqlTimeout as e:
            log(f"{name}: クエリがタイムアウト（{e}）")
            timeouts.append(name)
        except SparqlUnavailable as e:
            log(f"{name}: 利用できませんでした（{e}）")
        if name != ENDPOINT_ORDER[-1]:
            log(f"次のエンドポイント {ENDPOINT_ORDER[ENDPOINT_ORDER.index(name) + 1]} に切り替えます")
    if timeouts and len(timeouts) == len(ENDPOINT_ORDER):
        raise SparqlTimeout("all endpoints timed out")
    raise RuntimeError("すべての SPARQL エンドポイントで取得に失敗しました")


def qid(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def fetch_occupations() -> list[dict]:
    """経済学者とその下位職業（P279* で辿れるもの）を取得する。"""
    query = f"""
SELECT ?occ ?ja ?en WHERE {{
  ?occ wdt:P279* wd:{ROOT_OCCUPATION} .
  OPTIONAL {{ ?occ rdfs:label ?ja . FILTER(LANG(?ja) = "ja") }}
  OPTIONAL {{ ?occ rdfs:label ?en . FILTER(LANG(?en) = "en") }}
}}"""
    rows = sparql(query)
    occs: dict[str, str] = {}
    for r in rows:
        q = qid(r["occ"]["value"])
        label = (r.get("ja") or r.get("en") or {}).get("value", q)
        occs.setdefault(q, label)
    return [{"id": k, "label": v} for k, v in sorted(occs.items(), key=lambda kv: int(kv[0][1:]))]


PERSON_PATTERN = """
  ?person wdt:P31 wd:Q5 .
  ?article schema:about ?person ;
           schema:isPartOf <{jawiki}> ;
           schema:name ?title .
"""


def fetch_people_for(occ_ids: list[str], people: dict[str, str], depth: int = 0) -> None:
    """与えた職業 ID 群に属する人物を取得して people に追記する。

    P106/P279* の経路式より VALUES で職業を列挙する方がはるかに軽い。
    それでも WDQS 側でタイムアウトした場合は職業集合を半分に割って再帰する。
    """
    values = " ".join(f"wd:{q}" for q in occ_ids)
    query = f"""
SELECT DISTINCT ?person ?title WHERE {{
  VALUES ?occ {{ {values} }}
  ?person wdt:P106 ?occ .
{PERSON_PATTERN.format(jawiki=JAWIKI)}
}}"""
    indent = "  " * depth
    try:
        rows = sparql(query)
    except SparqlTimeout as e:
        if len(occ_ids) == 1:
            raise
        log(f"{indent}{len(occ_ids)} 職業の一括取得がタイムアウト（{e}）。2 分割して再試行します。")
        mid = len(occ_ids) // 2
        fetch_people_for(occ_ids[:mid], people, depth + 1)
        fetch_people_for(occ_ids[mid:], people, depth + 1)
        return
    before = len(people)
    for r in rows:
        people.setdefault(qid(r["person"]["value"]), r["title"]["value"])
    log(f"{indent}{len(occ_ids)} 職業: {len(rows)} 行、新規 {len(people) - before} 人（累計 {len(people)}）")


def fetch_people(occupations: list[dict], per_occupation: bool = False) -> dict[str, str]:
    people: dict[str, str] = {}
    ids = [o["id"] for o in occupations]
    if per_occupation:
        for i, occ in enumerate(occupations, 1):
            log(f"{i}/{len(occupations)} {occ['id']} {occ['label']}")
            fetch_people_for([occ["id"]], people)
    else:
        fetch_people_for(ids, people)
    return people


def is_economist_occupation(occ: dict) -> bool:
    if occ["id"] in EXTRA_EXCLUDE:
        return False
    if occ["id"] == ROOT_OCCUPATION or occ["id"] in EXTRA_INCLUDE:
        return True
    return bool(INCLUDE_LABEL_RE.search(occ["label"]))


def filter_occupations(occupations: list[dict]) -> list[dict]:
    kept = [o for o in occupations if is_economist_occupation(o)]
    dropped = [o for o in occupations if not is_economist_occupation(o)]
    if dropped:
        log("絞り込みで除外した下位職業: " + ", ".join(f"{o['label']}({o['id']})" for o in dropped))
    return kept


def load_previous_count(path: str) -> int | None:
    try:
        with open(path, encoding="utf-8") as f:
            return int(json.load(f).get("count", 0))
    except (OSError, ValueError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output", default="data/economists.json")
    ap.add_argument("--min-count", type=int, default=MIN_COUNT)
    ap.add_argument("--per-occupation", action="store_true", help="最初から職業ごとの分割取得を使う")
    ap.add_argument("--all-suboccupations", action="store_true",
                    help="絞り込みをせず、P279* で辿れる下位職業をすべて含める")
    ap.add_argument("--endpoint", choices=["auto", *ENDPOINTS], default="auto",
                    help="使う SPARQL エンドポイント（auto: wdqs → qlever の順に試す）")
    args = ap.parse_args()
    if args.endpoint != "auto":
        ENDPOINT_ORDER[:] = [args.endpoint]
    log(f"エンドポイント: {', '.join(ENDPOINT_ORDER)}")

    log("下位職業を取得中…")
    occupations = fetch_occupations()
    log(f"職業 {len(occupations)} 件（P279* で辿れるすべて）")
    if not args.all_suboccupations:
        occupations = filter_occupations(occupations)
        log(f"絞り込み後 {len(occupations)} 件")

    log("人物一覧を取得中…")
    people = fetch_people(occupations, per_occupation=args.per_occupation)
    log(f"人物 {len(people)} 件")

    # 異常値ガード: 取得失敗で既存データを壊さない
    if len(people) < args.min_count:
        log(f"件数が少なすぎます（{len(people)} < {args.min_count}）。保存を中止します。")
        return 1
    prev = load_previous_count(args.output)
    if prev and len(people) < prev * MIN_RATIO_TO_PREVIOUS:
        log(f"前回 {prev} 件に対して {len(people)} 件と大幅減。保存を中止します。")
        return 1

    items = [{"id": k, "title": v} for k, v in people.items()]
    items.sort(key=lambda x: (x["title"], x["id"]))
    out = {
        "generated_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "source": "Wikidata (SPARQL)",
        "root_occupation": ROOT_OCCUPATION,
        "wiki": JAWIKI,
        "occupations": occupations,
        "count": len(items),
        "people": items,
    }
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    log(f"{args.output} に保存しました（{len(items)} 件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
