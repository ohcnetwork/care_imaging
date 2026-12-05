#!/usr/bin/env python3
"""Read-only, real synthetic CARE UI checks and final presentation captures.

Uses actual login and study viewer sessions; no clinical record is mutated and no
API is mocked. Run after the coordinated runtime/browser window is released.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/e2e'))
from integrated_workflow import care_api, rendered_canvas  # noqa: E402


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', default='care-final', help='Distinct evidence filename prefix')
    parser.add_argument('--null-request-id', required=True, help='Existing synthetic encounterless ServiceRequest UUID')
    args=parser.parse_args()
    seed = json.loads((ROOT / 'artifacts/integration/seed-a.json').read_text())
    assert seed['synthetic_only'] and seed['tenant_id'].startswith('synthetic-')
    output = ROOT / 'artifacts/integration'
    base = 'http://127.0.0.1:3000'
    facility = seed['facility_id']
    imaging = f'/facility/{facility}/imaging'
    result = {'timestamp': datetime.now(timezone.utc).isoformat(),
              'timezone': 'Asia/Kolkata', 'read_only_clinical_records': True,
              'checks': [], 'screenshots': []}
    errors, external = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=shutil.which('chromium'),
            args=['--no-sandbox','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader'])
        context = browser.new_context(viewport={'width': 1600, 'height': 1300},
                                      timezone_id='Asia/Kolkata', service_workers='block')
        def guard(route):
            parsed = urlsplit(route.request.url)
            if parsed.scheme in {'http', 'https'} and parsed.hostname not in {'localhost','127.0.0.1'}:
                external.append(parsed.hostname); route.abort()
            else: route.continue_()
        context.route('**/*', guard)
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        def check(name):
            expect(page.locator('#app-loading')).to_be_hidden(timeout=30000)
            expect(page.get_by_text("Couldn't Load the Page", exact=True)).to_have_count(0)
            expect(page.get_by_role('alert')).to_have_count(0)
            result['checks'].append({'name':name,'url':page.url})
            print(name, flush=True)
        def capture(name):
            path=output/name.replace("care-final", args.prefix, 1);page.screenshot(path=str(path),full_page=True,animations="disabled")
            result['screenshots'].append(str(path.relative_to(ROOT)))
        try:
            page.goto(base+'/login')
            page.locator('#username').fill(seed['username']);page.locator('#password').fill(seed['password'])
            with page.expect_response(lambda r:urlsplit(r.url).path=='/api/v1/auth/login/' and r.request.method=='POST') as response:
                page.get_by_role('button',name='Sign in',exact=True).click()
            assert response.value.status==200
            config=care_api(page,'/api/care_imaging/config/')
            assert config['tenant']['id']==seed['tenant_id']
            order_id=seed.get('order_id') or seed['imaging_order_id']
            order=care_api(page,f'/api/care_imaging/orders/{order_id}/')
            assert order['facility']['id']==facility
            patient=order['patient']['id']
            page.goto(base+imaging)
            expect(page.get_by_test_id('order-row-'+order_id)).to_be_visible(timeout=30000)
            search=page.get_by_role('textbox',name='Search imaging orders');search.focus();page.keyboard.press('Tab')
            expect(page.get_by_role('button',name='Search',exact=True)).to_be_focused()
            manage=page.get_by_test_id('order-row-'+order_id).get_by_role('button',name='Manage',exact=True)
            assert manage.evaluate('''element => {
              const cell=element.closest('td').getBoundingClientRect();
              const table=element.closest('[data-slot=table-container]').getBoundingClientRect();
              const button=element.getBoundingClientRect();
              return cell.right<=table.right+1 && button.left>=table.left && button.right<=table.right;
            }'''), 'Clinical actions must remain within the visible table edge'
            check('technician worklist and keyboard search');capture('care-final-worklist.png')
            page.get_by_role('button',name='All statuses',exact=True).click()
            expect(page.get_by_role('menuitemradio',name='All',exact=True)).to_be_visible()
            capture('care-final-status-menu.png')
            page.keyboard.press('Escape')
            row=page.get_by_test_id('order-row-'+order_id)
            row.get_by_role('button',name='Manage',exact=True).click()
            dialog=page.get_by_role('dialog',name='Manage imaging order')
            expect(dialog).to_be_visible();expect(dialog.get_by_role('combobox',name='Next status',exact=True)).to_be_visible()
            capture('care-final-order-dialog.png')
            dialog.get_by_role('button',name='Close',exact=True).last.click()
            expect(dialog).to_be_hidden()

            page.set_viewport_size({'width':390,'height':844})
            expect(page.get_by_role('navigation',name='Imaging navigation')).to_be_visible()
            assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth'), 'Mobile document overflow'
            check('390px worklist without document overflow');capture('care-final-mobile.png')
            page.set_viewport_size({'width':1600,'height':1300})
            page.goto(base+imaging+f'/orders/{order_id}/report')
            expect(page.get_by_test_id('report-conclusion')).not_to_be_empty(timeout=30000)
            expect(page.get_by_text('Review and save the clinical interpretation.',exact=True)).to_be_visible()
            page.get_by_role('button',name='Launch image viewer',exact=True).click()
            frame_element=page.get_by_test_id('viewer-frame');expect(frame_element).to_be_visible(timeout=30000)
            frame=frame_element.element_handle().content_frame();rendered_canvas(frame)
            check('core report beside actual rendered OHIF stack');capture('care-final-report.png')
            frame.get_by_role('button',name='MPR',exact=True).click()
            frame.wait_for_function("() => !!document.querySelector('[data-testid=mpr-layout]')?.dataset.volumeGeometry",timeout=65000)
            frame.wait_for_function("""() => ['axial','coronal','sagittal'].every(plane=>{
              const canvas=document.querySelector(`[data-testid=mpr-${plane}] canvas`);
              if(!canvas||canvas.width<100||canvas.height<100)return false;
              const c=canvas.getContext('2d');if(!c)return false;
              const p=c.getImageData(0,0,canvas.width,canvas.height).data,levels=new Set();let bright=0;
              for(let i=0;i<p.length;i+=68)if(p[i]===p[i+1]&&p[i+1]===p[i+2]&&p[i+3]>0){levels.add(p[i]);if(p[i]>30)bright++;}
              return levels.size>8&&bright>100;
            })""",timeout=30000)
            result['mpr_geometry']=json.loads(frame.get_by_test_id('mpr-layout').get_attribute('data-volume-geometry'))
            check('three real rendered MPR planes');capture('care-final-MPR.png')
            page.get_by_role('button',name='End session',exact=True).click()
            page.goto(base+f'/facility/{facility}/service_requests/{order["service_request_id"]}')
            expect(page.get_by_role('link',name='Open images and report',exact=True)).to_be_visible(timeout=30000)
            check('generic core order entry')
            page.goto(base+f'/facility/{facility}/patient/{patient}')
            link=page.get_by_role('link',name='Imaging history',exact=True)
            expect(link).to_be_visible(timeout=30000);link.click()
            expect(page.get_by_role('region',name='Patient imaging history')).to_be_visible(timeout=30000)
            expect(page.get_by_role('link',name='Open study',exact=True).first).to_be_visible()
            check('actual patient action and acquired study history')
            if order.get('encounter_id'):
                page.goto(base+f'/facility/{facility}/patient/{patient}/encounter/{order["encounter_id"]}/service_requests')
                permitted = care_api(page, f'/api/v1/facility/{facility}/service_request/?encounter={order["encounter_id"]}&limit=100')
                expect(page.get_by_role('button', name='See Details', exact=True).first).to_be_visible(timeout=30000)
                page.get_by_role('button', name='See Details', exact=True).first.click()
                page.wait_for_url('**/service_requests/*')
                assert page.url.rsplit('/',1)[-1] in {item['id'] for item in permitted['results']}
                expect(page.get_by_role('link',name='Open images and report',exact=True)).to_be_visible(timeout=30000)
                check('existing encounter order button and generic imaging entry')
            null_request=args.null_request_id
            detail=care_api(page,f'/api/v1/facility/{facility}/service_request/{null_request}/')
            assert detail['encounter'] is None
            page.goto(base+f'/facility/{facility}/service_requests/{null_request}')
            expect(page.get_by_text('Patient details are unavailable for this request without an encounter.',exact=True)).to_be_visible(timeout=30000)
            expect(page.get_by_text('Reporting is unavailable here because patient details are missing.',exact=True)).to_be_visible()
            assert not page.locator('a[href*="undefined"]').count()
            check('legitimate null encounter request without invented patient navigation')
            for route,title in [('reconciliation','Reconciliation queue'),('admin','Imaging operations')]:
                page.goto(base+imaging+'/'+route)
                expect(page.get_by_role('heading',name=title,exact=True)).to_be_visible(timeout=30000)
                check(route+' without alerts')
            assert not errors,errors
            assert not external,external
            result.update(outcome='passed',page_errors=errors,external_requests=external)
        except Exception as error:
            result.update(outcome='failed',failure=str(error),page_errors=errors,external_requests=external)
            page.screenshot(path=str(output/f'{args.prefix}-failure.png'),full_page=True)
            raise
        finally:
            (output/f'{args.prefix}-ui-proof.json').write_text(json.dumps(result,indent=2)+'\n')
            browser.close()
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
