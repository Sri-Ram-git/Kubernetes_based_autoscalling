import json

with open("verification_evidence/raw_prometheus_telemetry.json") as f:
    data = json.load(f)

print("--- RAW REQUESTS COUNTER SERIES ---")
for s in data["queries"]["raw_requests_counter"]["result"]:
    print(s["metric"], "Value:", s["value"])

print("\n--- RPS RATE 1M ---")
print(data["queries"]["rps_rate_1m"]["result"])

print("\n--- CPU UTIL PRAH ---")
print(data["queries"]["cpu_util_prah"]["result"])

print("\n--- MEM UTIL PRAH ---")
print(data["queries"]["mem_util_prah"]["result"])
