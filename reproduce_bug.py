#!/usr/bin/env python3
"""
Prerequisites (run once before this script):

  docker compose -f app-7-parent-child/docker-compose.yml up -d
  # wait ~60 s for Vespa to start, then deploy:
  curl -X POST http://localhost:19071/application/v2/tenant/default/prepareandactivate \
    --data-binary @app-7-parent-child/target/application.zip \
    -H "Content-Type: application/zip"
  # build the zip first if needed:
  mvn clean package -DskipTests -f app-7-parent-child/pom.xml
"""

import json
import math
import random

from vespa.application import Vespa
from vespa.exceptions import VespaError

random.seed(42)

VESPA_URL     = "http://localhost"
VESPA_PORT    = 8080
EMBEDDING_DIM = 50
N_DOCS        = 400
TIMEOUT_MS    = 500
SOFT_FACTOR   = 0.1


def rand_embedding():
    vec  = [random.gauss(0, 1) for _ in range(EMBEDDING_DIM)]
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def feed(app):
    global_fields = json.loads(
        open("app-7-parent-child/feed/feed_news_source_ctr.json").read()
    )[0]["fields"]
    app.feed_data_point(
        schema="news_source_ctr", data_id="global",
        fields=global_fields, namespace="news_source_ctr",
    )

    half = N_DOCS // 2
    for i in range(1, N_DOCS + 1):
        ref = "id:news_source_ctr:news_source_ctr::global" if i <= half \
              else "id:news_source_ctr:news_source_ctr::does_not_exist"
        app.feed_data_point(
            schema="news", data_id=f"N{1000 + i}",
            fields={"news_id": f"N{1000 + i}", "embedding": {"values": rand_embedding()}, "source_ctr_ref": ref},
            namespace="news",
        )
    print(f"Fed 1 global doc + {N_DOCS} news docs ({half} valid ref, {half} dangling ref)")


def query(app):
    body = {
        "yql": f"select matchfeatures from sources news where ({{targetHits:{N_DOCS}}}nearestNeighbor(embedding, user_embedding))",
        "ranking":                     "bug_repro",
        "hits":                        N_DOCS,
        "timeout":                     f"{TIMEOUT_MS}ms",
        "ranking.softtimeout.enable":  "true",
        "ranking.softtimeout.factor":  str(SOFT_FACTOR),
        "presentation.summaryFields":  "matchfeatures",
        "input.query(user_embedding)": rand_embedding(),
        "input.query(source_query_tensor)":
            "{{source_id:reuters,market_id:us}:1.0,{source_id:bbc,market_id:eu}:0.5}",
    }
    try:
        result = app.query(body=body).get_json()
    except VespaError as exc:
        raw = str(exc)
        try:
            result = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        except Exception:
            result = {"raw_error": raw}

    print(json.dumps(result, indent=2))

    errors = result.get("root", {}).get("errors") or []
    if errors:
        print("\n*** ERRORS ***")
        for err in errors:
            print(f"  [{err.get('code')}] {err.get('summary')}: {err.get('message')}")
    else:
        coverage = result.get("root", {}).get("coverage", {})
        total    = result.get("root", {}).get("fields", {}).get("totalCount", "?")
        hits     = len(result.get("root", {}).get("children", []))
        print(f"\ncoverage={coverage.get('coverage')}%  nodes={coverage.get('nodes')}  total={total}  hits={hits}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--feed", action="store_true", help="Feed documents before querying")
    args = parser.parse_args()

    app = Vespa(url=VESPA_URL, port=VESPA_PORT)
    if args.feed:
        feed(app)
    query(app)
