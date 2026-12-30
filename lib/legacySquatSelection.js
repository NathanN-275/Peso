const LEGACY_SQUATS = new Set(['squat', 'front squat', 'box squat', 'goblet squat', 'zercher squat']);

// Explicit legacy names only. A new lift does not inherit bilateral pin/preflight behavior.
function isLegacySquat(exercise) {
  return typeof exercise === 'string' && LEGACY_SQUATS.has(exercise.trim().toLowerCase());
}
module.exports = { isLegacySquat };
