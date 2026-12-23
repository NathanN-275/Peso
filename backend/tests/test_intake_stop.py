from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from unittest import TestCase
from unittest.mock import MagicMock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.routes.budget_admission import IntakeMeasurement, evaluate_budget_admission, router
from app.services.config import Settings, get_settings


class IntakeStopTest(TestCase):
  def setUp(self):
    self.settings = Settings(backend_env='test', supabase_url='https://example.supabase.co',
                             supabase_service_role_key='test', budget_shutdown_token='test-token',
                             intake_stop_projected_monthly_usd=50,
                             object_storage_limit_bytes=1000, storage_block_ratio=0.95)
    self.client = MagicMock()
    self.patch_settings = patch('app.routes.budget_admission.get_settings', return_value=self.settings)
    self.patch_client = patch('app.routes.budget_admission.get_supabase_admin_client', return_value=self.client)
    self.patch_settings.start()
    self.patch_client.start()
    self.addCleanup(self.patch_settings.stop)
    self.addCleanup(self.patch_client.stop)

  def sample(self, **overrides):
    return IntakeMeasurement(**{'observed_at': datetime.now(timezone.utc),
      'actual_monthly_usd': Decimal('0'),
      'projected_monthly_usd': Decimal('10'), 'storage_used_bytes': 100, **overrides})

  def test_actual_spend_alerts_are_independent_of_forecast(self):
    result = evaluate_budget_admission(self.sample(projected_monthly_usd=Decimal('35')), 'test-token')
    self.assertEqual(result, {'stop_triggered': False, 'reasons': [], 'actual_spend_milestones_usd': []})
    for amount, expected in [('14.99', []), ('15', [15]), ('24.99', [15]),
                             ('25', [15, 25]), ('34.99', [15, 25]),
                             ('35', [15, 25, 35]), ('49.99', [15, 25, 35]),
                             ('50', [15, 25, 35, 50]), ('70', [15, 25, 35, 50])]:
      with self.subTest(actual=amount):
        self.client.reset_mock()
        actual = Decimal(amount)
        sample = self.sample(actual_monthly_usd=actual, projected_monthly_usd=actual)
        result = evaluate_budget_admission(sample, 'test-token')
        self.assertEqual(result['actual_spend_milestones_usd'], expected)
        self.assertEqual(result['stop_triggered'], actual >= Decimal('50'))
        if result['stop_triggered']:
          self.client.rpc.assert_called_once_with('disable_video_upload_admission', {})
        else:
          self.client.rpc.assert_not_called()

  def test_evaluate_checks_budget_token_before_body_validation(self):
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
      malformed = client.post('/internal/budget-admission/evaluate', json={},
                              headers={b'X-Budget-Token': b'bad\xc3\xa9'})
      self.assertEqual(malformed.status_code, 401)
      unauth_empty = client.post('/internal/budget-admission/evaluate', json={})
      wrong_empty = client.post('/internal/budget-admission/evaluate', json={},
                                headers={'X-Budget-Token': 'wrong'})
      auth_empty = client.post('/internal/budget-admission/evaluate', json={},
                               headers={'X-Budget-Token': 'test-token'})
    self.assertEqual(unauth_empty.status_code, 401)
    self.assertEqual(wrong_empty.status_code, 401)
    self.assertEqual(auth_empty.status_code, 422)
    self.client.rpc.assert_not_called()

  def test_projection_below_actual_is_rejected_without_changing_admission(self):
    sample = self.sample(actual_monthly_usd='50.00', projected_monthly_usd='49.99')
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
      payload = sample.model_dump(mode='json')
      unauthorized = client.post('/internal/budget-admission/evaluate', json=payload)
      response = client.post('/internal/budget-admission/evaluate', json=payload,
                             headers={'X-Budget-Token': 'test-token'})
    self.assertEqual(unauthorized.status_code, 401)
    self.assertEqual(response.status_code, 422)
    self.assertIn('incurred', response.json()['detail'])
    self.client.rpc.assert_not_called()

  def test_equality_at_spend_or_storage_threshold_stops_intake(self):
    for sample, reason in [(self.sample(projected_monthly_usd=Decimal('50')), 'projected_spend'),
                           (self.sample(storage_used_bytes=950), 'storage_pressure')]:
      with self.subTest(reason=reason):
        self.client.reset_mock()
        result = evaluate_budget_admission(sample, 'test-token')
        self.assertTrue(result['stop_triggered'])
        self.assertEqual(result['reasons'], [reason])
        self.client.rpc.assert_called_once_with('disable_video_upload_admission', {})

  def test_healthy_measurement_never_reenables_a_previous_stop(self):
    evaluate_budget_admission(self.sample(storage_used_bytes=950), 'test-token')
    self.client.reset_mock()
    self.assertFalse(evaluate_budget_admission(self.sample(), 'test-token')['stop_triggered'])
    self.client.rpc.assert_not_called()

  def test_wrong_token_and_missing_threshold_cannot_change_admission(self):
    with self.assertRaises(HTTPException) as error:
      evaluate_budget_admission(self.sample(), 'wrong')
    self.assertEqual(error.exception.status_code, 401)
    with patch('app.routes.budget_admission.get_settings', return_value=replace(self.settings, intake_stop_projected_monthly_usd=None)):
      with self.assertRaises(HTTPException) as error:
        evaluate_budget_admission(self.sample(), 'test-token')
    self.assertEqual(error.exception.status_code, 503)
    self.client.rpc.assert_not_called()

  def test_stale_and_future_measurements_are_rejected(self):
    for delta in (-301, 31):
      with self.subTest(delta=delta), self.assertRaises(HTTPException) as error:
        evaluate_budget_admission(self.sample(observed_at=datetime.now(timezone.utc)+timedelta(seconds=delta)), 'test-token')
      self.assertEqual(error.exception.status_code, 422)
    self.client.rpc.assert_not_called()

  def test_invalid_measurements_are_not_treated_as_zero(self):
    for changes in ({'projected_monthly_usd': 'NaN'}, {'projected_monthly_usd': -1},
                    {'actual_monthly_usd': 'NaN'}, {'actual_monthly_usd': -1},
                    {'storage_used_bytes': -1}, {'storage_used_bytes': True}, {'observed_at': datetime.now()}):
      with self.subTest(changes=changes), self.assertRaises(ValidationError):
        self.sample(**changes)

  def test_database_failure_is_not_reported_as_success(self):
    self.client.rpc.return_value.execute.side_effect = RuntimeError('unavailable')
    with self.assertRaises(RuntimeError):
      evaluate_budget_admission(self.sample(storage_used_bytes=950), 'test-token')

  def test_unreviewed_or_invalid_config_does_not_silently_choose_a_threshold(self):
    environment = {'BACKEND_ENV': 'test', 'SUPABASE_URL': 'https://example.supabase.co',
                   'SUPABASE_SERVICE_ROLE_KEY': 'test', 'CLEANUP_JOB_TOKEN': 'test'}
    self.addCleanup(get_settings.cache_clear)
    with patch.dict(os.environ, environment, clear=True):
      get_settings.cache_clear()
      self.assertIsNone(get_settings().intake_stop_projected_monthly_usd)
      for value in ('0', '-1', '51', 'nan', '35.5'):
        os.environ['INTAKE_STOP_PROJECTED_MONTHLY_USD'] = value
        get_settings.cache_clear()
        with self.subTest(value=value), self.assertRaises(RuntimeError):
          get_settings()
      os.environ['INTAKE_STOP_PROJECTED_MONTHLY_USD'] = '35'
      get_settings.cache_clear()
      self.assertEqual(get_settings().intake_stop_projected_monthly_usd, 35)
