#!/usr/bin/env bash
set -euo pipefail

BASE_URL="http://localhost:8000"
API_KEY="supersecretapikey"
AUTH=(-H "X-API-Key: $API_KEY")

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
fail() { echo -e "${RED}[FAIL]${NC} $1"; }
section() { echo -e "\n${YELLOW}=== $1 ===${NC}"; }

# pretty-print JSON without jq dependency
pjson() { python3 -m json.tool 2>/dev/null || cat; }

# extract field from JSON without jq
json_field() { python3 -c "import sys,json; print(json.load(sys.stdin)['$1'])"; }

# ──────────────────────────────────────────────
section "1. Health check"
# ──────────────────────────────────────────────

STATUS=$(curl -s -o /dev/null -w "%{http_code}" "$BASE_URL/health")
if [ "$STATUS" = "200" ]; then
  pass "GET /health → 200"
  curl -s "$BASE_URL/health" | pjson
else
  fail "GET /health → $STATUS (expected 200)"
fi

# ──────────────────────────────────────────────
section "2. Auth - missing API key"
# ──────────────────────────────────────────────

STATUS=$(curl -s -o /dev/null -w "%{http_code}" \
  -X POST "$BASE_URL/api/v1/payments" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"amount":"10.00","currency":"RUB","description":"test","webhook_url":"https://example.com/hook"}')
if [ "$STATUS" = "422" ] || [ "$STATUS" = "401" ]; then
  pass "No API key → $STATUS"
else
  fail "No API key → $STATUS (expected 401/422)"
fi

# ──────────────────────────────────────────────
section "3. Auth - wrong API key"
# ──────────────────────────────────────────────

STATUS=$(curl -s -o /dev/null -w "%{http_code}" \
  -X POST "$BASE_URL/api/v1/payments" \
  -H "X-API-Key: wrongkey" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"amount":"10.00","currency":"RUB","description":"test","webhook_url":"https://example.com/hook"}')
if [ "$STATUS" = "401" ]; then
  pass "Wrong API key → 401"
else
  fail "Wrong API key → $STATUS (expected 401)"
fi

# ──────────────────────────────────────────────
section "4. Create payment - success (RUB)"
# ──────────────────────────────────────────────

IDEM_KEY=$(uuidgen)
RESPONSE=$(curl -s -w "\n%{http_code}" -X POST "$BASE_URL/api/v1/payments" \
  "${AUTH[@]}" \
  -H "Idempotency-Key: $IDEM_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "250.50",
    "currency": "RUB",
    "description": "Order #1",
    "metadata": {"order_id": 1, "user_id": "abc"},
    "webhook_url": "https://example.com/hook"
  }')
BODY=$(echo "$RESPONSE" | head -n -1)
STATUS=$(echo "$RESPONSE" | tail -n 1)

if [ "$STATUS" = "202" ]; then
  pass "POST /payments → 202"
  echo "$BODY" | pjson
  PAYMENT_ID=$(echo "$BODY" | json_field payment_id)
  echo "  → payment_id: $PAYMENT_ID"
else
  fail "POST /payments → $STATUS (expected 202)"
  echo "$BODY"
  exit 1
fi

# ──────────────────────────────────────────────
section "5. Create payment - USD"
# ──────────────────────────────────────────────

RESPONSE=$(curl -s -w "\n%{http_code}" -X POST "$BASE_URL/api/v1/payments" \
  "${AUTH[@]}" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "99.9900",
    "currency": "USD",
    "description": "Dollar payment",
    "webhook_url": "https://example.com/hook"
  }')
BODY=$(echo "$RESPONSE" | head -n -1)
STATUS=$(echo "$RESPONSE" | tail -n 1)
[ "$STATUS" = "202" ] && pass "USD payment → 202" || fail "USD payment → $STATUS"
echo "$BODY" | pjson

# ──────────────────────────────────────────────
section "6. Idempotency - same key returns same payment, no duplicate"
# ──────────────────────────────────────────────

RESPONSE2=$(curl -s -w "\n%{http_code}" -X POST "$BASE_URL/api/v1/payments" \
  "${AUTH[@]}" \
  -H "Idempotency-Key: $IDEM_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "999.00",
    "currency": "EUR",
    "description": "This should be ignored",
    "webhook_url": "https://example.com/other"
  }')
BODY2=$(echo "$RESPONSE2" | head -n -1)
STATUS2=$(echo "$RESPONSE2" | tail -n 1)
PAYMENT_ID2=$(echo "$BODY2" | json_field payment_id)

if [ "$STATUS2" = "202" ] && [ "$PAYMENT_ID" = "$PAYMENT_ID2" ]; then
  pass "Idempotent repeat → same payment_id ($PAYMENT_ID2)"
else
  fail "Idempotency broken: status=$STATUS2, id=$PAYMENT_ID2 (expected $PAYMENT_ID)"
fi

# ──────────────────────────────────────────────
section "7. Get payment - pending"
# ──────────────────────────────────────────────

RESPONSE=$(curl -s -w "\n%{http_code}" "$BASE_URL/api/v1/payments/$PAYMENT_ID" \
  "${AUTH[@]}")
BODY=$(echo "$RESPONSE" | head -n -1)
STATUS=$(echo "$RESPONSE" | tail -n 1)

if [ "$STATUS" = "200" ]; then
  pass "GET /payments/$PAYMENT_ID → 200"
  echo "$BODY" | pjson
else
  fail "GET /payments/$PAYMENT_ID → $STATUS (expected 200)"
fi

# ──────────────────────────────────────────────
section "8. Validation - invalid amount (negative)"
# ──────────────────────────────────────────────

STATUS=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE_URL/api/v1/payments" \
  "${AUTH[@]}" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"amount":"-1.00","currency":"RUB","description":"bad","webhook_url":"https://example.com/hook"}')
[ "$STATUS" = "422" ] && pass "Negative amount → 422" || fail "Negative amount → $STATUS (expected 422)"

# ──────────────────────────────────────────────
section "9. Validation - invalid currency"
# ──────────────────────────────────────────────

STATUS=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE_URL/api/v1/payments" \
  "${AUTH[@]}" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"amount":"10.00","currency":"GBP","description":"bad","webhook_url":"https://example.com/hook"}')
[ "$STATUS" = "422" ] && pass "Invalid currency GBP → 422" || fail "Invalid currency → $STATUS (expected 422)"

# ──────────────────────────────────────────────
section "10. Validation - invalid webhook URL"
# ──────────────────────────────────────────────

STATUS=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE_URL/api/v1/payments" \
  "${AUTH[@]}" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"amount":"10.00","currency":"RUB","description":"bad","webhook_url":"not-a-url"}')
[ "$STATUS" = "422" ] && pass "Invalid webhook URL → 422" || fail "Invalid webhook URL → $STATUS (expected 422)"

# ──────────────────────────────────────────────
section "11. Validation - missing Idempotency-Key header"
# ──────────────────────────────────────────────

STATUS=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE_URL/api/v1/payments" \
  "${AUTH[@]}" \
  -H "Content-Type: application/json" \
  -d '{"amount":"10.00","currency":"RUB","description":"test","webhook_url":"https://example.com/hook"}')
[ "$STATUS" = "422" ] && pass "Missing Idempotency-Key → 422" || fail "Missing Idempotency-Key → $STATUS (expected 422)"

# ──────────────────────────────────────────────
section "12. Validation - Idempotency-Key not a UUID"
# ──────────────────────────────────────────────

STATUS=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE_URL/api/v1/payments" \
  "${AUTH[@]}" \
  -H "Idempotency-Key: not-a-uuid" \
  -H "Content-Type: application/json" \
  -d '{"amount":"10.00","currency":"RUB","description":"test","webhook_url":"https://example.com/hook"}')
[ "$STATUS" = "422" ] && pass "Non-UUID Idempotency-Key → 422" || fail "Non-UUID Idempotency-Key → $STATUS (expected 422)"

# ──────────────────────────────────────────────
section "13. Get payment - not found"
# ──────────────────────────────────────────────

FAKE_ID="00000000-0000-0000-0000-000000000000"
STATUS=$(curl -s -o /dev/null -w "%{http_code}" "$BASE_URL/api/v1/payments/$FAKE_ID" \
  "${AUTH[@]}")
[ "$STATUS" = "404" ] && pass "GET non-existent payment → 404" || fail "GET non-existent → $STATUS (expected 404)"

# ──────────────────────────────────────────────
section "14. Wait for consumer to process payment (~15s)"
# ──────────────────────────────────────────────

echo "  Waiting up to 15 seconds for payment to be processed..."
CURRENT_STATUS="pending"
for i in $(seq 1 15); do
  sleep 1
  CURRENT_STATUS=$(curl -s "$BASE_URL/api/v1/payments/$PAYMENT_ID" \
    "${AUTH[@]}" | json_field status)
  echo "  [$i/15] status = $CURRENT_STATUS"
  if [ "$CURRENT_STATUS" = "succeeded" ] || [ "$CURRENT_STATUS" = "failed" ]; then
    pass "Payment processed → $CURRENT_STATUS"
    curl -s "$BASE_URL/api/v1/payments/$PAYMENT_ID" "${AUTH[@]}" | pjson
    break
  fi
done

if [ "$CURRENT_STATUS" = "pending" ]; then
  fail "Payment still pending after 15s - check worker logs"
fi

# ──────────────────────────────────────────────
section "15. Summary"
# ──────────────────────────────────────────────
echo ""
echo "  RabbitMQ UI: http://localhost:15672  (guest/guest)"
echo "  Swagger UI:  http://localhost:8000/docs"
echo "  ReDoc:       http://localhost:8000/redoc"
