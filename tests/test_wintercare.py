"""Automated unit and integration tests for WinterCare (Flask + LocalStack DynamoDB)."""
import os
import re
import sys
import unittest
from unittest.mock import patch
from urllib.error import URLError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as wc_app
from aws_config import D, E, M, R, V, db, ensure_tables, records
from domain import make_tracking_id, normalize_donation, normalize_match, normalize_request
from matching import WEIGHTS as MATCH_WEIGHTS, confirm_allocations, recommend_matches, score_pair
from security import csv_safe, mask_contact
from weather import get_weather_for_city
from wpi import calculate_wpi, classify_wpi


def extract_csrf(html):
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    return m.group(1) if m else ''


def extract_nonce(html):
    m = re.search(r'name="submit_nonce"\s+value="([^"]+)"', html)
    return m.group(1) if m else ''


class UnitTests(unittest.TestCase):
    def test_wpi_tiers_and_weights(self):
        self.assertEqual(classify_wpi(85)[0], 'Critical')
        self.assertEqual(classify_wpi(65)[0], 'High')
        self.assertEqual(classify_wpi(45)[0], 'Moderate')
        self.assertEqual(classify_wpi(20)[0], 'Low')

        req = {
            'urgency': 'Critical',
            'quantity': 60,
            'remaining': 60,
            'beneficiaries': 180,
            'days_waiting': 10,
            'days_until_due': 0,
            'beneficiaries_estimated': False,
        }
        wx = {'available': True, 'cold_severity': 100, 'risk_level': 'Extreme Cold', 'min_temp_c': 1.0}
        res = calculate_wpi(req, wx)
        self.assertGreaterEqual(res['score'], 80)
        self.assertEqual(res['category'], 'Critical')
        self.assertTrue(res['weather_used'])

        # Fallback without weather must NOT claim weather was used
        res_no_wx = calculate_wpi(req, {'available': False})
        self.assertFalse(res_no_wx['weather_used'])
        self.assertGreaterEqual(res_no_wx['score'], 80)

    def test_weather_graceful_fallback(self):
        with patch('weather.urllib.request.urlopen', side_effect=URLError('offline')):
            wx = get_weather_for_city('Bengaluru', force_refresh=True)
            self.assertFalse(wx['available'])
            self.assertNotIn('current_temp_c', wx)
            self.assertIn('unavailable', wx['error'].lower())

        wx_unknown = get_weather_for_city('Atlantis-Nowhere')
        self.assertFalse(wx_unknown['available'])

    def test_matching_weights_sum_to_one(self):
        self.assertAlmostEqual(sum(MATCH_WEIGHTS.values()), 1.0, places=5)

    def test_csv_safe_and_contact_masking(self):
        self.assertEqual(csv_safe('=CMD()'), "'=CMD()")
        self.assertEqual(csv_safe('+123'), "'+123")
        self.assertEqual(csv_safe('Safe text'), 'Safe text')
        self.assertEqual(mask_contact('donor@example.com'), 'do***@example.com')
        self.assertEqual(mask_contact('+91 98765 43210'), '***-***-3210')

    def test_score_pair_same_city_and_incompatible(self):
        d = normalize_donation({'donation_id': 'u-d1', 'name': 'D', 'location': 'Bengaluru', 'area': 'Indiranagar', 'item': 'Blankets', 'quantity': 40, 'remaining': 40})
        r_ok = normalize_request({'request_id': 'u-r1', 'name': 'S', 'location': 'Bengaluru', 'area': 'Indiranagar', 'item': 'Blankets', 'quantity': 50, 'remaining': 50, 'urgency': 'Critical', 'beneficiaries': 80})
        r_bad_item = normalize_request({'request_id': 'u-r2', 'name': 'S', 'location': 'Bengaluru', 'item': 'Jackets', 'quantity': 10, 'remaining': 10, 'urgency': 'Critical'})
        r_bad_city = normalize_request({'request_id': 'u-r3', 'name': 'S', 'location': 'Mumbai', 'item': 'Blankets', 'quantity': 10, 'remaining': 10, 'urgency': 'Critical'})

        wpi_info = calculate_wpi(r_ok)
        scored = score_pair(d, r_ok, wpi_info, allow_nearby=False)
        self.assertIsNotNone(scored)
        self.assertEqual(scored['suggested_qty'], 40)
        self.assertTrue(scored['is_partial'])
        self.assertIn('Recommended because', scored['explanation'])
        self.assertIsNone(score_pair(d, r_bad_item, wpi_info, allow_nearby=False))
        self.assertIsNone(score_pair(d, r_bad_city, wpi_info, allow_nearby=False))


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_tables()
        wc_app.app.config['TESTING'] = True

    def setUp(self):
        self.client = wc_app.app.test_client()
        self.cleanup_donations = []
        self.cleanup_requests = []
        self.cleanup_matches = []
        self.cleanup_volunteers = []
        self.cleanup_events = []

    def tearDown(self):
        for did in self.cleanup_donations:
            db.Table(D).delete_item(Key={'donation_id': did})
        for rid in self.cleanup_requests:
            db.Table(R).delete_item(Key={'request_id': rid})
        for mid in self.cleanup_matches:
            db.Table(M).delete_item(Key={'match_id': mid})
        for vid in self.cleanup_volunteers:
            db.Table(V).delete_item(Key={'volunteer_id': vid})
        for eid in self.cleanup_events:
            db.Table(E).delete_item(Key={'event_id': eid})

    def test_all_primary_routes_render(self):
        routes = [
            '/', '/donate', '/donations', '/request', '/requests',
            '/matching', '/wpi', '/dashboard', '/volunteers',
            '/deliveries', '/track', '/map', '/aws-status', '/demo-guide',
            '/api/health', '/api/aws-status', '/api/dashboard-data',
            '/api/matches/recommend', '/api/wpi',
        ]
        for path in routes:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, f'Route {path} returned {resp.status_code}')

    def test_csrf_enforced(self):
        resp = self.client.post('/donate', data={'name': 'Test', 'location': 'Pune', 'item': 'Blankets', 'quantity': '5'})
        self.assertEqual(resp.status_code, 403)

    def test_aws_status_json_and_404(self):
        resp = self.client.get('/aws-status?format=json')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data['connected'])
        self.assertEqual(data['status'], 'Connected')
        self.assertNotIn('AUTH_TOKEN', str(data).upper())

        resp404 = self.client.get('/nonexistent-route-xyz')
        self.assertEqual(resp404.status_code, 404)

    def test_end_to_end_donation_request_match_delivery_and_safety(self):
        # 1. Create unique test city so it never collides with seeded demo cities
        test_city = 'Testville'

        # Validation failure check on donation form
        page = self.client.get('/donate')
        html = page.get_data(as_text=True)
        csrf = extract_csrf(html)
        nonce = extract_nonce(html)
        bad = self.client.post('/donate', data={
            'csrf_token': csrf, 'submit_nonce': nonce,
            'name': '', 'location': test_city, 'item': 'Blankets',
            'quantity': '-5', 'condition': 'New', 'pickup_mode': 'Pickup',
        })
        self.assertEqual(bad.status_code, 200)
        self.assertIn('valid', bad.get_data(as_text=True).lower())

        # Valid donation
        page = self.client.get('/donate')
        html = page.get_data(as_text=True)
        csrf, nonce = extract_csrf(html), extract_nonce(html)
        resp_d = self.client.post('/donate', data={
            'csrf_token': csrf, 'submit_nonce': nonce,
            'name': 'UnitTest Donor', 'contact': 'test@example.org',
            'location': test_city, 'area': 'North Block', 'item': 'Blankets',
            'quantity': '50', 'condition': 'New', 'pickup_mode': 'Pickup',
        }, follow_redirects=False)
        self.assertEqual(resp_d.status_code, 302)
        d_id = resp_d.headers['Location'].split('/')[-2]
        self.cleanup_donations.append(d_id)

        # Confirmation & non-official acknowledgment
        confirm_resp = self.client.get(f'/donations/{d_id}/confirm')
        self.assertEqual(confirm_resp.status_code, 200)
        ack_resp = self.client.get(f'/acknowledgment/{d_id}')
        self.assertEqual(ack_resp.status_code, 200)
        self.assertIn('not a tax receipt', ack_resp.get_data(as_text=True).lower())

        # 2. Create two competing shelter requests (High=30, Medium=25 => partial fulfillment!)
        def create_req(name, qty, urg):
            rp = self.client.get('/request').get_data(as_text=True)
            rr = self.client.post('/request', data={
                'csrf_token': extract_csrf(rp), 'submit_nonce': extract_nonce(rp),
                'name': name, 'location': test_city, 'area': 'North Block',
                'item': 'Blankets', 'quantity': str(qty), 'beneficiaries': str(qty + 10),
                'urgency': urg, 'required_by': '2026-12-21',
            }, follow_redirects=False)
            self.assertEqual(rr.status_code, 302)
            rid = rr.headers['Location'].split('/')[-2]
            self.cleanup_requests.append(rid)
            return rid

        r1 = create_req('UT Critical Shelter', 30, 'Critical')
        r2 = create_req('UT Medium Shelter', 25, 'Medium')

        # 3. Preview recommendations — expect 30 + 20 (partial!)
        recs = [x for x in recommend_matches(allow_nearby=False) if x['location'] == test_city]
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]['request_id'], r1)
        self.assertEqual(recs[0]['suggested_qty'], 30)
        self.assertEqual(recs[1]['request_id'], r2)
        self.assertEqual(recs[1]['suggested_qty'], 20)
        self.assertTrue(recs[1]['is_partial'])

        # 4. Atomic confirm via matching module
        created, skipped = confirm_allocations([(d_id, r1), (d_id, r2)])
        self.assertEqual(len(created), 2)
        self.assertEqual(sum(c['quantity'] for c in created), 50)
        self.assertEqual(len(skipped), 0)
        self.cleanup_matches.extend([c['match_id'] for c in created])

        # 5. Re-running matching creates zero duplicate allocations
        created_again, _ = confirm_allocations([(d_id, r1), (d_id, r2)])
        self.assertEqual(len(created_again), 0)

        # 6. Register two volunteers & test atomic conditional claim safety
        vp = self.client.get('/volunteers').get_data(as_text=True)
        v_csrf = extract_csrf(vp)
        self.client.post('/volunteers', data={'csrf_token': v_csrf, 'name': 'UT Vol A', 'city': test_city, 'vehicle': 'Van'})
        self.client.post('/volunteers', data={'csrf_token': v_csrf, 'name': 'UT Vol B', 'city': test_city, 'vehicle': 'Bike'})
        vols = [v for v in records(V) if v['city'] == test_city]
        self.cleanup_volunteers.extend([v['volunteer_id'] for v in vols])
        self.assertEqual(len(vols), 2)

        match_id = created[0]['match_id']
        dp = self.client.get('/deliveries').get_data(as_text=True)
        d_csrf = extract_csrf(dp)

        # First claim succeeds
        c1 = self.client.post(f'/deliveries/{match_id}/claim', data={'csrf_token': d_csrf, 'volunteer_id': vols[0]['volunteer_id']}, follow_redirects=True)
        self.assertIn('assigned to', c1.get_data(as_text=True).lower())

        # Second claim by another volunteer is blocked by conditional write!
        c2 = self.client.post(f'/deliveries/{match_id}/claim', data={'csrf_token': d_csrf, 'volunteer_id': vols[1]['volunteer_id']}, follow_redirects=True)
        self.assertIn('already claimed', c2.get_data(as_text=True).lower())

        # Advance status to Delivered
        st = self.client.post(f'/deliveries/{match_id}/status', data={'csrf_token': d_csrf, 'status': 'Delivered', 'note': 'Handed over'}, follow_redirects=True)
        self.assertIn('delivered', st.get_data(as_text=True).lower())

        # 7. Track page shows public tracking ID cleanly
        del_tid = make_tracking_id('DEL', match_id)
        tr = self.client.get(f'/track/{del_tid}')
        self.assertEqual(tr.status_code, 200)
        self.assertIn('Delivered', tr.get_data(as_text=True))

        # 8. CSV export includes test record
        csv_resp = self.client.get('/report.csv?type=allocations&city=' + test_city)
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn('UnitTest Donor', csv_resp.get_data(as_text=True))

        # Cleanup events generated for these entities
        for ev in records(E):
            if ev.get('entity_id') in (d_id, r1, r2, match_id, *[v['volunteer_id'] for v in vols]):
                self.cleanup_events.append(ev['event_id'])


if __name__ == '__main__':
    unittest.main()
