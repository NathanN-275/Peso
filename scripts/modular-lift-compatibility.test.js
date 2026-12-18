const test = require('node:test');
const assert = require('node:assert/strict');
const { isLegacySquat } = require('../lib/legacySquatSelection');
const { getSideSquatRecordingGuidance } = require('../lib/sideSquatRecordingGuidancePolicy');
const { shouldShowFrontMotionTrails } = require('../lib/frontTrackingPolicy');
test('experimental split squat never inherits bilateral guidance or frontal motion trails', () => {
  for (const label of ['Bulgarian Split Squat', 'Unlisted Squat']) {
    assert.equal(isLegacySquat(label), false);
    assert.equal(getSideSquatRecordingGuidance({exercise: label, angle: 'Side'}), null);
    assert.equal(shouldShowFrontMotionTrails({exercise: label, cameraView: 'Front'}), false);
  }
  for (const label of ['Squat', 'Front Squat', 'Goblet Squat', 'Box Squat', 'Zercher Squat']) {
    assert.equal(isLegacySquat(label), true);
    assert.equal(shouldShowFrontMotionTrails({exercise: label, cameraView: 'Front'}), true);
  }
});
