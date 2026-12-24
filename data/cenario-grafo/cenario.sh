#!/usr/bin/env bash
# Local scenario for the knowledge graph with LightRAG (ADR-0032).
# Usage: KEY=vrag_... bash data/cenario-grafo/cenario.sh
# Optional: API_URL (default http://localhost:8000), KB (default demo-grafo),
#   GRAPH_PROVIDER (default coarena), GRAPH_MODEL (default ergo-1-0),
#   GRAPH_MAX_TOKENS (default 16384), GRAPH_TIMEOUT in seconds (default 1800).
# Needs: curl, python3, a running API with VLADE_GRAPH__DATABASE_URL, a key with role admin
# (creating a base needs admin; a writer key works when the base already exists).
set -euo pipefail

API_URL="${API_URL:-http://localhost:8000}"
KB="${KB:-demo-grafo}"
GRAPH_PROVIDER="${GRAPH_PROVIDER:-coarena}"
GRAPH_MODEL="${GRAPH_MODEL:-ergo-1-0}"
GRAPH_MAX_TOKENS="${GRAPH_MAX_TOKENS:-16384}"
GRAPH_TIMEOUT="${GRAPH_TIMEOUT:-1800}"
DIR="$(cd "$(dirname "$0")" && pwd)"
: "${KEY:?Set KEY to an API key with the admin role}"

AUTH=(-H "Authorization: Bearer ${KEY}")
JSON=(-H "Content-Type: application/json")
BASE="${API_URL}/v1/knowledge-bases/${KB}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

step() { printf '\n=== %s\n' "$*"; }
job_status() { curl -sS "${AUTH[@]}" "${API_URL}/v1/jobs/$1"; }

step "1. Create the base ${KB} with the graph on (${GRAPH_PROVIDER} ${GRAPH_MODEL})"
python3 - "$KB" "$GRAPH_PROVIDER" "$GRAPH_MODEL" "$GRAPH_MAX_TOKENS" > "$TMP/kb.json" <<'EOF'
import json, sys
slug, provider, model, tokens = sys.argv[1:5]
print(json.dumps({
    "slug": slug,
    "name": "Demo grafo: contos de fadas",
    "config": {
        "graph": {"enabled": True, "provider": provider, "model": model,
                  "max_output_tokens": int(tokens)},
        "retrieval": {"retrievers": ["dense", "lexical", "graph"]},
    },
}))
EOF
code=$(curl -sS -o "$TMP/out.json" -w '%{http_code}' "${AUTH[@]}" "${JSON[@]}" \
  -d @"$TMP/kb.json" "${API_URL}/v1/knowledge-bases")
case "$code" in
  200|201) echo "created" ;;
  409)
    echo "already exists"
    curl -sS "${AUTH[@]}" "$BASE" | python3 -c '
import json, sys
graph = json.load(sys.stdin)["config"]["graph"]
if not graph["enabled"]:
    sys.exit("The base exists without the graph. Use another KB=<slug>.")
print("graph on:", graph["provider"], graph["model"], "max_output_tokens", graph["max_output_tokens"])'
    ;;
  *) echo "HTTP $code"; cat "$TMP/out.json"; exit 1 ;;
esac

step "2. Send the documents"
: > "$TMP/jobs.txt"
for file in "${DIR}"/documentos/*.md; do
  # external_id = file name: a new run updates the same document, or skips it when unchanged.
  curl -sS "${AUTH[@]}" -F "file=@${file};type=text/markdown" -F "external_id=$(basename "$file")" \
    "${BASE}/documents" > "$TMP/out.json"
  python3 - "$(basename "$file")" "$TMP/out.json" >> "$TMP/jobs.txt" <<'EOF'
import json, sys
name, path = sys.argv[1:3]
r = json.load(open(path))
if "job" not in r:
    sys.exit(f"{name}: {r}")
state = "skipped (unchanged)" if r["skipped"] else "queued"
print(f"{name}: {state}", file=sys.stderr)
if not r["skipped"]:
    print(name, r["job"]["id"])
EOF
done

step "3. Wait for the ingestion and collect the graph jobs"
: > "$TMP/graph.txt"
while read -r name job; do
  for _ in $(seq 1 90); do
    job_status "$job" > "$TMP/job.json"
    status=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["status"])' "$TMP/job.json")
    case "$status" in succeeded|failed|cancelled) break ;; esac
    sleep 2
  done
  graph=$(python3 -c 'import json,sys; print((json.load(open(sys.argv[1])).get("result") or {}).get("graph_job_id", ""))' "$TMP/job.json")
  echo "${name}: ingestion ${status}${graph:+, graph job ${graph}}"
  if [ -n "$graph" ]; then
    echo "$name $graph" >> "$TMP/graph.txt"
  fi
done < "$TMP/jobs.txt"
if [ ! -s "$TMP/graph.txt" ]; then
  echo "No new graph job. The documents did not change, or the server has no graph."
fi

step "4. Wait for the graph extraction (up to ${GRAPH_TIMEOUT}s; each file calls the model)"
deadline=$(( $(date +%s) + GRAPH_TIMEOUT ))
while read -r name job; do
  while :; do
    job_status "$job" > "$TMP/job.json"
    status=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["status"])' "$TMP/job.json")
    case "$status" in succeeded|failed|cancelled) break ;; esac
    [ "$(date +%s)" -ge "$deadline" ] && { status="still ${status} (timeout)"; break; }
    sleep 5
  done
  python3 - "$name" "$status" "$TMP/job.json" <<'EOF'
import json, sys
name, status, path = sys.argv[1:4]
job = json.load(open(path))
line = f"{name}: graph {status}"
if job.get("result"):
    line += f" ({job['result'].get('chunks', '?')} chunk(s))"
if job.get("error"):
    line += f" | {job['error'].get('code')}: {job['error'].get('message')}"
print(line)
EOF
done < "$TMP/graph.txt"

read -r -d '' SHOW_GRAPH <<'EOF' || true
import json, sys
r = json.load(sys.stdin)
if "entities" not in r:
    print("error: %s" % r)
    sys.exit(0)
print("%d entities, %d relations, %d chunks" % (len(r["entities"]), len(r["relations"]), len(r["chunks"])))
for e in r["entities"][:8]:
    print("  entity   %s (%s)" % (e["name"], e["type"]))
for rel in r["relations"][:8]:
    print("  relation %s -> %s: %s" % (rel["source"], rel["target"], rel["keywords"]))
for c in r["chunks"][:4]:
    print("  chunk    [%s] %s" % (c["rank"], c["document_title"]))
EOF
show_graph() { python3 -c "$SHOW_GRAPH"; }

step "5. Graph search, mode local: Dorothea Viehmann"
curl -sS "${AUTH[@]}" "${JSON[@]}" -d '{"query": "Dorothea Viehmann", "mode": "local"}' \
  "${BASE}/graph/search" | show_graph

step "6. Graph search, mode global: quem escreveu versões de Cinderela"
curl -sS "${AUTH[@]}" "${JSON[@]}" \
  -d '{"query": "Quem escreveu versões de Cinderela?", "mode": "global"}' \
  "${BASE}/graph/search" | show_graph

step "7. Question with the graph retriever in the fusion"
curl -sS "${AUTH[@]}" "${JSON[@]}" \
  -d '{"question": "Por que algumas versões dos irmãos Grimm se parecem com as de Perrault?"}' \
  "${BASE}/query" | python3 -c '
import json, sys
r = json.load(sys.stdin)
print(r.get("answer") or r)
for c in r.get("citations", []):
    print("  [%s] %s" % (c["index"], c["document_title"]))'
