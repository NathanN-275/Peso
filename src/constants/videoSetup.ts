import {
  FRONT_BODY_PIN_NAMES,
  TRACKING_PIN_NAMES,
  type TrackingPinName,
} from '../types/trackingSetup';

import { isLegacySquat } from '../../lib/legacySquatSelection';
export { isLegacySquat };

export const EXERCISE_OPTIONS = [
  'Squat',
  'Front Squat',
  'Zercher Squat',
  'Box Squat',
  'Goblet Squat',
  'Bench Press',
  'Incline Bench Press',
  'Deadlift',
  'Romanian Deadlift',
  'Overhead Press',
  'Barbell Row',
] as const;

// The upload flow asks for both the lift and the camera angle.
export const ANGLE_OPTIONS = ['Side', 'Front'] as const;

export type ExerciseOption = (typeof EXERCISE_OPTIONS)[number];
export type CameraAngle = (typeof ANGLE_OPTIONS)[number];

export type VideoSetupSelection = {
  exercise: ExerciseOption;
  angle: CameraAngle;
};

const PRESSING_EXERCISES: ReadonlySet<ExerciseOption> = new Set([
  'Bench Press',
  'Incline Bench Press',
  'Overhead Press',
]);
const SQUAT_PIN_NAMES: readonly TrackingPinName[] = ['shoulder', 'hip', 'knee', 'ankle', 'barbell'];
const PRESSING_PIN_NAMES: readonly TrackingPinName[] = ['wrist', 'elbow', 'shoulder', 'barbell'];

export function supportsPinAssistedTracking(selection: VideoSetupSelection | null) {
  return Boolean(
    isLegacySquat(selection?.exercise)
    || (selection && PRESSING_EXERCISES.has(selection.exercise))
  );
}

export function trackingPinNames(selection: VideoSetupSelection | null): readonly TrackingPinName[] {
  if (selection && PRESSING_EXERCISES.has(selection.exercise)) {
    return PRESSING_PIN_NAMES;
  }

  if (selection?.angle === 'Front' && isLegacySquat(selection.exercise)) {
    return FRONT_BODY_PIN_NAMES;
  }

  if (selection?.angle === 'Side' && isLegacySquat(selection.exercise)) {
    return SQUAT_PIN_NAMES;
  }

  return TRACKING_PIN_NAMES;
}

export function trackingBarbellTarget(selection: VideoSetupSelection | null) {
  return selection?.angle === 'Front' ? ('bar_center' as const) : ('near_side_collar' as const);
}
