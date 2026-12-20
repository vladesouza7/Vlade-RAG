#!/usr/bin/env bash
# Local scenario for OKF v0.2 and the LLM-Wiki (ADR-0033).
# Usage: KEY=vrag_... bash data/cenario-okf-wiki/cenario.sh
# Optional: API_URL (default http://localhost:8000), KB (default demo-okf-wiki).
# Needs: curl, python3, a running API with VLADE_WIKI__ENABLED=true, a key with role writer or admin.
set -euo pipefail

API_URL="${API_URL:-http://localhost:8000}"
KB="${KB:-demo-okf-wiki}"
DIR="$(cd "$(dirname "$0")" && pwd)"
: "${KEY:?Set KEY to an API key with the writer or admin role}"

AUTH=(-H "Authorization: Bearer ${KEY}")
JSON=(-H "Content-Type: application/json")
BASE="${API_URL}/v1/knowledge-bases/${KB}"

step() { printf '\n=== %s\n' "$*"; }
pretty() { python3 -c 'import json, sys; print(json.dumps(json.load(sys.stdin), ensure_ascii=False, indent=2))'; }

step "1. Create the base ${KB} (an existing base is kept)"
code=$(curl -sS -o /tmp/okf-kb.json -w '%{http_code}' "${AUTH[@]}" "${JSON[@]}" \
  -d "{\"slug\": \"${KB}\", \"name\": \"Demo OKF e LLM-Wiki\"}" "${API_URL}/v1/knowledge-bases")
case "$code" in
  200|201) echo "created" ;;
  409) echo "already exists" ;;
  *) echo "HTTP $code"; cat /tmp/okf-kb.json; exit 1 ;;
esac

step "2. Send the Markdown documents with OKF frontmatter"
for file in "${DIR}"/documentos/*.md; do
  # external_id = file name: a new run updates the same document, or skips it when unchanged.
  curl -sS "${AUTH[@]}" -F "file=@${file};type=text/markdown" -F "external_id=$(basename "$file")" \
    "${BASE}/documents" \
    | python3 -c 'import json, sys; r = json.load(sys.stdin); print(r.get("document_id"), "skipped" if r.get("skipped") else "queued")'
done

step "3. Wait for the ingestion"
for _ in $(seq 1 60); do
  pending=$(curl -sS "${AUTH[@]}" "${BASE}/documents" \
    | python3 -c 'import json, sys; print(sum(d["status"] not in ("published", "failed") for d in json.load(sys.stdin)))')
  [ "$pending" = "0" ] && break
  sleep 2
done
curl -sS "${AUTH[@]}" "${BASE}/documents" | python3 -c '
import json, sys
for d in json.load(sys.stdin):
    print("%-10s %s" % (d["status"], d["title"]))'

step "4. OKF: search only the drafts (filter okf_status = draft)"
curl -sS "${AUTH[@]}" "${JSON[@]}" \
  -d '{"query": "adaptações do conto", "top_k": 3, "filters": {"okf_status": "draft"}}' \
  "${BASE}/search" | python3 -c '
import json, sys
for h in json.load(sys.stdin)["results"]:
    meta = h["metadata"]
    print("- %s | okf_type=%s okf_status=%s" % (h["document_title"], meta.get("okf_type"), meta.get("okf_status")))'

step "5. OKF: ask a question only about the Theme documents (filter okf_type = Theme)"
curl -sS "${AUTH[@]}" "${JSON[@]}" \
  -d '{"question": "Qual é a moral do conto?", "filters": {"okf_type": "Theme"}}' \
  "${BASE}/query" | python3 -c '
import json, sys
r = json.load(sys.stdin)
print(r.get("answer") or r)
for c in r.get("citations", []):
    print("  [%s] %s" % (c["index"], c["document_title"]))'

step "6. LLM-Wiki: synthesize the page barba-azul.md from the base"
curl -sS "${AUTH[@]}" "${JSON[@]}" \
  -d '{"subject": "Barba Azul", "path": "barba-azul.md"}' \
  "${BASE}/wiki/synthesize" | python3 -c '
import json, sys
r = json.load(sys.stdin)
print(r.get("content") or r)'

step "7. LLM-Wiki: list the pages (index.md and log.md are kept by the server)"
curl -sS "${AUTH[@]}" "${BASE}/wiki/pages" | python3 -c '
import json, sys
for p in json.load(sys.stdin):
    print("- %-16s type=%-8s %s" % (p["path"], p["type"], p.get("title") or ""))'

step "8. LLM-Wiki: lint (broken links, orphan pages, stale pages)"
curl -sS "${AUTH[@]}" -X POST "${BASE}/wiki/lint" | pretty
