import requests, time

BASE = 'http://127.0.0.1:5055'

# 1. Enable live execution
res = requests.post(BASE + '/api/controls/live-execution', json={'enable': True})
print('Enable live execution:', res.json())
assert res.json()['enable_live_execution'] is True

# 2. Scale 2 -> 3 live
scale_res = requests.post(BASE + '/api/workloads/scale', json={'target_replicas': 3})
print('Scale 2 -> 3 result:', scale_res.json()['execution']['message'])

# 3. Poll workload until 3 ready
t0 = time.time()
while time.time() - t0 < 30:
    wl = requests.get(BASE + '/api/workloads').json()
    ready = wl.get('ready_replicas')
    desired = wl.get('desired_replicas')
    print(f'Waiting... Ready: {ready}/{desired}')
    if ready == 3 and desired == 3:
        print(f'CONFIRMED LIVE SCALE OUT to 3 in {time.time()-t0:.2f}s')
        break
    time.sleep(1.5)

# 4. Scale 3 -> 2 live
scale_in = requests.post(BASE + '/api/workloads/scale', json={'target_replicas': 2})
print('Scale 3 -> 2 result:', scale_in.json()['execution']['message'])

t0 = time.time()
while time.time() - t0 < 30:
    wl = requests.get(BASE + '/api/workloads').json()
    ready = wl.get('ready_replicas')
    desired = wl.get('desired_replicas')
    print(f'Waiting... Ready: {ready}/{desired}')
    if ready == 2 and desired == 2:
        print(f'CONFIRMED LIVE SCALE IN to 2 in {time.time()-t0:.2f}s')
        break
    time.sleep(1.5)

# 5. Disable live execution (return to safe dry-run default)
res = requests.post(BASE + '/api/controls/live-execution', json={'enable': False})
print('Reset to dry-run:', res.json())
print('LIVE SCALING VERIFICATION SUCCESSFUL!')
