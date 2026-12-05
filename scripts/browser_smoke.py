#!/usr/bin/env python3
"""Real browser workflow with persisted diagnostics; optional real local model.

When called by coordinated_acceptance, the local ASGI server lives in the same
process, so the security gate can reuse only its trusted process-local evidence.
"""
import argparse
import json
import os
import shutil
import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run_browser(output, provider=None, model=None):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    evidence = output.parent / (output.stem + '-evidence')
    evidence.mkdir(exist_ok=False)
    checks = []
    errors = []
    start = time.monotonic()
    report = {'status': 'fail', 'checks': checks, 'page_errors': errors,
              'evidence_dir': str(evidence), 'autonomous_requested': bool(model)}
    server = worker = sock = None
    try:
        from playwright.sync_api import sync_playwright, expect
        import uvicorn
        from agentforge.api import create_app
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        sock.listen(128)
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(create_app(evidence / 'runs'), host='127.0.0.1', port=port,
                                               log_level='warning', timeout_graceful_shutdown=5))
        worker = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        worker.start()
        deadline = time.monotonic() + 20
        while not server.started:
            if not worker.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError('local API did not start')
            time.sleep(.05)
        url = f'http://127.0.0.1:{port}'
        with sync_playwright() as pw:
            exe = os.environ.get('AGENTFORGE_CHROMIUM') or shutil.which('chromium') or shutil.which('chromium-browser')
            browser = pw.chromium.launch(**({'executable_path': exe} if exe else {}), headless=True)
            try:
                page = browser.new_page()
                page.set_default_timeout(20000)
                page.on('pageerror', lambda error: errors.append(str(error)))

                def get(path):
                    response = page.request.get(url + '/api/v1' + path, timeout=30000)
                    if not response.ok:
                        raise RuntimeError(f'API {path}: {response.status}')
                    return response.json()

                def latest_job():
                    jobs = get('/experiments')
                    if not jobs:
                        raise RuntimeError('browser did not create an experiment')
                    return jobs[0]

                def launch(task, agent, repetitions=1):
                    page.locator('[data-page=launch]').click()
                    page.locator('#task').select_option(task)
                    page.locator('#agent').select_option(agent)
                    page.locator('#backend').select_option('docker' if agent == 'local' else 'native')
                    page.locator('#runsCount').fill(str(repetitions))
                    if agent == 'local':
                        page.locator('#provider').select_option(provider)
                        page.locator('#discover').click()
                        page.wait_for_function('(model) => Array.from(document.querySelectorAll("#installed-models option")).some(o => o.value === model)', arg=model, timeout=10000)
                        page.locator('#model').fill(model)
                        page.locator('#profile').select_option('balanced')
                    with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/api/v1/experiments')) as response:
                        page.locator('#launchform button[type=submit]').click()
                    if response.value.status != 202:
                        raise RuntimeError('browser launch rejected: ' + response.value.text())
                    return response.value.json()['id']

                def wait_job(id, statuses, seconds):
                    until = time.monotonic() + seconds
                    while time.monotonic() < until:
                        job = get('/experiments/' + id)
                        if job['status'] in statuses:
                            return job
                        if job['status'] in ('INFRASTRUCTURE_ERROR', 'CANCELLED', 'INTERRUPTED'):
                            raise RuntimeError('unexpected job terminal state: ' + str(job))
                        page.wait_for_timeout(500)
                    raise TimeoutError('job did not reach ' + str(statuses))

                try:
                    page.goto(url)
                    expect(page.locator('#metrics')).to_contain_text('Registered incidents')
                    checks.append('overview')
                    page.locator('[data-page=system]').click()
                    expect(page.locator('#integrationHealth')).to_contain_text('capability')
                    checks.append('integration health')
                    id = launch('configuration-drift-recovery', 'scripted')
                    job = wait_job(id, {'COMPLETED'}, 60)
                    expect(page.locator('#live')).to_contain_text('COMPLETED')
                    checks.append('scripted launch and live completion')
                    page.locator('[data-page=results]').click()
                    page.get_by_role('button', name='Inspect').first.click()
                    expect(page.locator('#evaluation')).to_contain_text('strict_success')
                    expect(page.locator('#trajectory')).to_contain_text('action')
                    checks.append('evaluation and trajectory')
                    if model:
                        # A real provider request, a recorded attempt and final
                        # independent result are required, not merely an enabled UI.
                        id = launch('configuration-drift-recovery', 'local')
                        job = wait_job(id, {'COMPLETED'}, 900)
                        expect(page.locator('#live')).to_contain_text('COMPLETED')
                        expect(page.locator('#liveactions')).to_contain_text('decision')
                        row = get('/episodes/' + job['result'][0]['id'])
                        if not row.get('agent_runtime', {}).get('steps') or row.get('model') != model or row.get('provider') != provider:
                            raise RuntimeError('no genuine recorded local-model attempt')
                        checks.append('autonomous launch and recorded decisions')
                        report['autonomous_episode'] = row
                        page.locator('[data-page=results]').click()
                        page.get_by_role('button', name='Inspect').first.click()
                        expect(page.locator('#evaluation')).to_contain_text('agent_runtime')
                        expect(page.locator('#trajectory')).to_contain_text('decision')
                        checks.append('autonomous evaluation and trajectory')
                        # Cancel an actually active episode. Multiple repetitions
                        # reduce the chance of the whole job finishing first.
                        id = launch('cache-consistency-recovery', 'local', 20)
                        until = time.monotonic() + 180
                        while time.monotonic() < until:
                            job = get('/experiments/' + id)
                            ep = job.get('episode_id')
                            if job['status'] == 'RUNNING' and ep and any(e['kind']=='started' for e in get('/episodes/'+ep+'/trajectory')):
                                break
                            if job['status'] not in ('QUEUED', 'RUNNING'):
                                raise RuntimeError('cancellation job ended before active cancellation')
                            page.wait_for_timeout(200)
                        else:
                            raise TimeoutError('no active episode to cancel')
                        # The latest row is the just-launched job; verify identity
                        # through the API before clicking its scoped Cancel control.
                        if latest_job()['id'] != id:
                            raise RuntimeError('unexpected concurrent browser experiment')
                        row = page.locator('#experiments tr').filter(has_text='cache-consistency-recovery').first
                        row.get_by_role('button', name='Cancel').click()
                        cancelled = wait_job(id, {'CANCELLED'}, 60)
                        if not any(r['status']=='CANCELLED' for r in cancelled['result'] or []):
                            raise RuntimeError('only queued/inter-episode cancellation observed')
                        checks.append('active episode cancellation')
                    page.locator('[data-page=export]').click()
                    page.locator('#exportformat').select_option('offline-rl')
                    page.locator('#exportbutton').click()
                    expect(page.locator('#exportresult')).to_contain_text('"records": 1')
                    checks.append('actual eligible trajectory export')
                    page.locator('[data-page=analytics]').click()
                    expect(page.locator('#comparison')).to_contain_text('scripted')
                    if model:
                        expect(page.locator('#comparison')).to_contain_text('local')
                    checks.append('analytics')
                    page.locator('[data-page=system]').click()
                    expect(page.locator('#resources')).to_contain_text('disk_free_bytes')
                    checks.append('resources')
                    if errors:
                        raise RuntimeError('browser page errors: ' + str(errors))
                    report['status'] = 'pass'
                finally:
                    try:
                        page.screenshot(path=str(evidence / 'last-page.png'), timeout=5000)
                    except Exception as exc:
                        report['screenshot_error'] = str(exc)
            finally:
                browser.close()
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    finally:
        if server:
            server.should_exit = True
        if worker:
            worker.join(15)
            if worker.is_alive():
                report['status'] = 'fail'
                report['shutdown_error'] = 'local server did not shut down cleanly'
        if sock:
            sock.close()
        report['duration_sec'] = round(time.monotonic() - start, 3)
        output.write_text(json.dumps(report, indent=2))
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--output', default='browser-results.json')
    p.add_argument('--provider', choices=['ollama', 'llama.cpp'])
    p.add_argument('--model')
    a = p.parse_args()
    if bool(a.provider) != bool(a.model):
        p.error('provider and model must be supplied together')
    report = run_browser(a.output, a.provider, a.model)
    print('Browser:', report['status'], report.get('error', ''), 'checks:', len(report['checks']))
    return 0 if report['status'] == 'pass' else 1


if __name__ == '__main__':
    raise SystemExit(main())
