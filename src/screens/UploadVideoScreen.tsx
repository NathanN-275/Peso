import { Ionicons } from '@expo/vector-icons';
import * as ImagePicker from 'expo-image-picker';
import Constants, { AppOwnership } from 'expo-constants';
import { useEffect, useRef, useState } from 'react';
import { LayoutChangeEvent } from 'react-native';
import {
  ActivityIndicator,
  Alert,
  Linking,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useAuth } from '../../context/AuthContext';
import {
  fetchAnalysisResult,
  fetchVideoStatus,
  runVideoQualityPreflight,
  testBackendConnection,
  triggerVideoAnalysis,
} from '../../lib/backendApi';
import {
  backendAuthRecoveryMessage,
  getFreshBackendAccessToken,
  isBackendAuthError,
} from '../../lib/backendAuth';
import {
  getVideoSubmissionFailureMessage,
} from '../../lib/backendErrorPolicy';
import type { VideoSubmissionFailurePhase } from '../../lib/backendErrorPolicy';
import {
  cleanupUploadedVideoForAnalysis,
  uploadVideoForAnalysis,
} from '../../lib/videoUpload';
import type { UploadVideoForAnalysisResult } from '../../lib/videoUpload';
import {
  cancelAnalysisRun,
  createAnalysisRun,
  isAnalysisRunCurrent,
} from '../../lib/analysisRunPolicy';
import type { AnalysisRun } from '../../lib/analysisRunPolicy';
import Button from '../components/Button';
import ConfirmationDialog from '../components/ConfirmationDialog';
import SelectedVideoPreview from '../components/SelectedVideoPreview';
import SideSquatRecordingGuide from '../components/SideSquatRecordingGuide';
import TrackingPinSetupModal from '../components/TrackingPinSetupModal';
import VideoSetupModal from '../components/VideoSetupModal';
import {
  isLegacySquat,
  supportsPinAssistedTracking,
  trackingBarbellTarget,
  trackingPinNames,
  VideoSetupSelection,
} from '../constants/videoSetup';
import AnalysisReviewScreen from './AnalysisReviewScreen';
import {
  QualityPreflightResult,
  VideoAnalysisResult,
  VideoAnalysisStatus,
} from '../types/videoAnalysis';
import tokens from '../theme/tokens';
import { measureSubmissionPhase } from '../../lib/submissionTiming';
import type { TrackingSetup } from '../types/trackingSetup';
import { createLocalVideoThumbnail, getUriScheme } from '../utils/localVideoThumbnail';
import { resolveVideoDurationMs } from '../../lib/videoDurationPolicy';
import {
  getQualityPreflightQueueDecision,
  requiresQualityPreflight,
} from '../../lib/qualityPreflightPolicy';
import { usesMobileUploadFlow } from '../../lib/uploadSurfacePolicy';

type UploadVideoScreenProps = {
  sourceMode?: 'camera' | 'library';
  initialSelectedVideo?: ImagePicker.ImagePickerAsset | null;
  initialVideoSetup?: VideoSetupSelection | null;
  isSelectionSupported?: (selection: VideoSetupSelection) => boolean;
  unsupportedSelectionMessage?: string;
  onBack?: () => void;
  onRecordVideoPress?: () => void;
  onAnalysisQueued?: (activity: {
    videoId: string;
    jobId: string | null;
    status: VideoAnalysisStatus;
    sourceFileName?: string | null;
  }) => void;
  onAnalysisSaved?: (videoId: string) => void | Promise<void>;
};

function formatFileSize(fileSize?: number | null) {
  // Present file sizes in the same units users expect from upload dialogs.
  if (typeof fileSize !== 'number') {
    return null;
  }

  return `${(fileSize / (1024 * 1024)).toFixed(1)} MB`;
}

function formatStatusLabel(status: VideoAnalysisStatus) {
  // Map backend status values to readable progress text.
  switch (status) {
    case 'uploaded':
      return 'Uploaded';
    case 'queued':
      return 'Queued for analysis';
    case 'processing':
      return 'Analyzing video';
    case 'completed':
      return 'Analysis complete';
    case 'failed':
      return 'Analysis failed';
    default:
      return status;
  }
}

function isAnalysisInProgress(status: VideoAnalysisStatus | null) {
  // Queue and processing are the two active analysis states.
  return status === 'queued' || status === 'processing';
}

function formatFlagLabel(value: string) {
  // Convert snake_case result flags into display labels.
  return value.replace(/_/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function formatPercent(value?: number | null) {
  // Format quality metrics as percentages for the review summary.
  if (typeof value !== 'number' || Number.isNaN(value)) {
    return null;
  }

  return `${Math.round(value * 100)}%`;
}

function getSetupKey(setup?: VideoSetupSelection | null) {
  return setup ? `${setup.exercise}:${setup.angle}` : null;
}

export default function UploadVideoScreen({
  sourceMode = 'library',
  initialSelectedVideo = null,
  initialVideoSetup = null,
  isSelectionSupported = () => true,
  unsupportedSelectionMessage = 'This video setup is not supported yet.',
  onBack,
  onRecordVideoPress,
  onAnalysisQueued,
  onAnalysisSaved,
}: UploadVideoScreenProps) {
  // This screen handles selection, upload, queueing, and polling.
  const { user } = useAuth();
  const isWeb = Platform.select<boolean>({ web: true, default: false }) ?? false;
  const { width: viewportWidth } = useWindowDimensions();
  const mobileUploadFlow = usesMobileUploadFlow({ isWeb, viewportWidth });
  const [permissionStatus, setPermissionStatus] = useState<ImagePicker.PermissionStatus | null>(null);
  const [cameraPermissionStatus, setCameraPermissionStatus] = useState<ImagePicker.PermissionStatus | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [setupModalVisible, setSetupModalVisible] = useState(!initialVideoSetup);
  const [videoSetup, setVideoSetup] = useState<VideoSetupSelection | null>(initialVideoSetup);
  const setupSupported = videoSetup !== null && isSelectionSupported(videoSetup);
  const [selectedVideo, setSelectedVideo] = useState<ImagePicker.ImagePickerAsset | null>(null);
  const [resolvedVideoDurationMs, setResolvedVideoDurationMs] = useState<number | null>(null);
  const [trackingSetup, setTrackingSetup] = useState<TrackingSetup | null>(null);
  const [trackingDetailsExpanded, setTrackingDetailsExpanded] = useState(false);
  const [trackingPinModalVisible, setTrackingPinModalVisible] = useState(false);
  const [removePinsDialogVisible, setRemovePinsDialogVisible] = useState(false);
  const [screenLayout, setScreenLayout] = useState({ width: 0, height: 0 });
  const [uploading, setUploading] = useState(false);
  const [analysisRunning, setAnalysisRunning] = useState(false);
  const [analysisVideoId, setAnalysisVideoId] = useState<string | null>(null);
  const [analysisStatus, setAnalysisStatus] = useState<VideoAnalysisStatus | null>(null);
  const [analysisResult, setAnalysisResult] = useState<VideoAnalysisResult | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [quotaWarningMessage, setQuotaWarningMessage] = useState<string | null>(null);
  const [qualityPreflight, setQualityPreflight] = useState<QualityPreflightResult | null>(null);
  const [pendingQualityUpload, setPendingQualityUpload] = useState<UploadVideoForAnalysisResult | null>(null);
  const [qualityAdvisoryAcknowledged, setQualityAdvisoryAcknowledged] = useState(false);
  const [thumbnailUri, setThumbnailUri] = useState<string | null>(null);
  const [displayedVideoSizeBytes, setDisplayedVideoSizeBytes] = useState<number | null>(null);
  const analysisStartInFlightRef = useRef(false);
  const analysisQueuedForVideoRef = useRef<string | null>(null);
  const analysisRunGenerationRef = useRef(0);
  const activeAnalysisRunRef = useRef<AnalysisRun | null>(null);
  const analysisPollInFlightRef = useRef(false);
  const initializedVideoUriRef = useRef<string | null>(null);
  const initializedSetupKeyRef = useRef<string | null>(getSetupKey(initialVideoSetup));
  const pendingQualityUploadRef = useRef<UploadVideoForAnalysisResult | null>(null);
  const activeUploadedVideoRef = useRef<UploadVideoForAnalysisResult | null>(null);

  const rememberPendingQualityUpload = (upload: UploadVideoForAnalysisResult | null) => {
    pendingQualityUploadRef.current = upload;
    setPendingQualityUpload(upload);
  };

  const discardPendingQualityUpload = async () => {
    const pendingUpload = pendingQualityUploadRef.current;
    if (!pendingUpload) {
      return;
    }

    rememberPendingQualityUpload(null);
    await cleanupUploadedVideoForAnalysis({
      videoId: pendingUpload.videoId,
      storagePath: pendingUpload.storagePath,
    });
    setAnalysisVideoId(null);
    setAnalysisStatus(null);
  };

  const analysisRunIsCurrent = (run: AnalysisRun) => (
    isAnalysisRunCurrent(analysisRunGenerationRef.current, run)
  );

  const cancelActiveAnalysis = () => {
    const run = activeAnalysisRunRef.current;
    const activeUpload = activeUploadedVideoRef.current;
    const queuedVideoId = analysisQueuedForVideoRef.current;
    activeUploadedVideoRef.current = null;
    if (activeUpload && queuedVideoId !== activeUpload.videoId) {
      if (pendingQualityUploadRef.current?.videoId === activeUpload.videoId) {
        pendingQualityUploadRef.current = null;
        setPendingQualityUpload(null);
      }
      void cleanupUploadedVideoForAnalysis({
        videoId: activeUpload.videoId,
        storagePath: activeUpload.storagePath,
      });
    }
    if (run) {
      analysisRunGenerationRef.current = cancelAnalysisRun(analysisRunGenerationRef.current, run);
    } else {
      analysisRunGenerationRef.current += 1;
    }
    activeAnalysisRunRef.current = null;
    analysisStartInFlightRef.current = false;
    analysisQueuedForVideoRef.current = null;
    analysisPollInFlightRef.current = false;
    setUploading(false);
    setAnalysisRunning(false);
    setAnalysisVideoId(null);
    setAnalysisStatus(null);
    setAnalysisResult(null);
    setStatusMessage(null);
    setErrorMessage(null);
  };

  const handleSelectedVideo = (asset: ImagePicker.ImagePickerAsset) => {
    // Selecting a new asset clears any old analysis state.
    void discardPendingQualityUpload();
    cancelActiveAnalysis();
    analysisStartInFlightRef.current = false;
    analysisQueuedForVideoRef.current = null;
    analysisPollInFlightRef.current = false;
    setSelectedVideo(asset);
    setResolvedVideoDurationMs(resolveVideoDurationMs({ pickerDurationMs: asset.duration }));
    setTrackingSetup(null);
    setTrackingDetailsExpanded(false);
    setTrackingPinModalVisible(false);
    setRemovePinsDialogVisible(false);
    setAnalysisVideoId(null);
    setAnalysisStatus(null);
    setAnalysisResult(null);
    setErrorMessage(null);
    setStatusMessage(null);
    setQuotaWarningMessage(null);
    setQualityPreflight(null);
    setQualityAdvisoryAcknowledged(false);
    rememberPendingQualityUpload(null);
    setDisplayedVideoSizeBytes(
      typeof asset.fileSize === 'number' && !Number.isNaN(asset.fileSize) ? asset.fileSize : null
    );
  };

  useEffect(() => {
    if (!initialSelectedVideo?.uri || initializedVideoUriRef.current === initialSelectedVideo.uri) {
      return;
    }

    initializedVideoUriRef.current = initialSelectedVideo.uri;
    handleSelectedVideo(initialSelectedVideo);
    setSetupModalVisible(!initialVideoSetup);
  }, [initialSelectedVideo?.uri, initialVideoSetup]);

  useEffect(() => {
    if (!initialVideoSetup) {
      return;
    }

    const nextInitialSetupKey = getSetupKey(initialVideoSetup);
    if (initializedSetupKeyRef.current === nextInitialSetupKey) {
      return;
    }

    initializedSetupKeyRef.current = nextInitialSetupKey;

    const setupChanged =
      videoSetup?.exercise !== initialVideoSetup.exercise ||
      videoSetup?.angle !== initialVideoSetup.angle;

    setVideoSetup(initialVideoSetup);
    if (setupChanged) {
      setTrackingSetup(null);
      setTrackingDetailsExpanded(false);
      setRemovePinsDialogVisible(false);
    }
    setSetupModalVisible(false);
  }, [initialVideoSetup]);

  const handoffToQueuedAnalysis = async (activity: {
    videoId: string;
    jobId: string | null;
    status: VideoAnalysisStatus;
  }) => {
    if (isWeb && onAnalysisQueued) {
      setUploading(false);
      setAnalysisRunning(false);
      setStatusMessage(null);
      onAnalysisQueued({ ...activity, sourceFileName: selectedVideo?.fileName ?? null });
      return;
    }
    // Keep the successful queue state visible long enough for people to
    // understand why the app is returning to Home.
    setUploading(false);
    setAnalysisRunning(true);
    setStatusMessage('Upload complete. Taking you back to Home…');
    await new Promise<void>((resolve) => setTimeout(resolve, 450));

    if (onAnalysisQueued) {
      try {
        onAnalysisQueued(activity);
      } catch (callbackError) {
        console.warn('Analysis was queued, but the Home handoff failed.', callbackError);
        setAnalysisRunning(false);
        setStatusMessage(null);
      }
      return;
    }

    setAnalysisRunning(false);
    setStatusMessage(null);
  };

  const handleStartAnalysis = async () => {
    // Upload first, then ask the backend to begin analysis.
    if (analysisStartInFlightRef.current || uploading || isAnalysisInProgress(analysisStatus)) {
      return;
    }

    if (analysisResult) {
      setStatusMessage(null);
      setErrorMessage(null);
      return;
    }

    if (analysisVideoId && analysisQueuedForVideoRef.current === analysisVideoId) {
      return;
    }

    if (!selectedVideo) {
      setStatusMessage(null);
      setErrorMessage('Choose a video before starting analysis.');
      return;
    }

    if (!videoSetup || !setupSupported) {
      setSetupModalVisible(true);
      setStatusMessage(null);
      setErrorMessage(videoSetup
        ? unsupportedSelectionMessage
        : 'Select an exercise and camera angle before starting analysis.');
      return;
    }

    if (!user) {
      setStatusMessage(null);
      setErrorMessage('You must be logged in to upload and analyze a video.');
      return;
    }

    setErrorMessage(null);
    setStatusMessage(null);
    setQuotaWarningMessage(null);
    setUploading(true);
    setAnalysisRunning(true);
    analysisStartInFlightRef.current = true;
    const run = createAnalysisRun(analysisRunGenerationRef.current);
    analysisRunGenerationRef.current = run.generation;
    activeAnalysisRunRef.current = run;
    let uploadedVideo: UploadVideoForAnalysisResult | null = null;
    let failurePhase: VideoSubmissionFailurePhase = 'upload';

    try {
      // Start with a backend health check so failures are clearer.
      setStatusMessage('Checking backend connection...');
      await testBackendConnection(run.controller.signal);

      if (!analysisRunIsCurrent(run)) {
        return;
      }

      const uploadResult = await uploadVideoForAnalysis({
        signal: run.controller.signal,
        asset: selectedVideo,
        exercise: videoSetup.exercise,
        angle: videoSetup.angle,
        sourceType: sourceMode === 'camera' ? 'camera' : 'camera_roll',
        trackingSetup,
        durationMs: resolvedVideoDurationMs,
        onStatusChange: (message) => {
          if (analysisRunIsCurrent(run)) {
            setStatusMessage(message);
          }
        },
        onQuotaWarning: (message) => {
          if (analysisRunIsCurrent(run)) {
            setQuotaWarningMessage(message);
          }
        },
      });
      uploadedVideo = uploadResult;
      activeUploadedVideoRef.current = uploadResult;

      if (!analysisRunIsCurrent(run)) {
        if (activeUploadedVideoRef.current?.videoId === uploadResult.videoId) {
          activeUploadedVideoRef.current = null;
          void cleanupUploadedVideoForAnalysis({
            videoId: uploadResult.videoId,
            storagePath: uploadResult.storagePath,
          });
        }
        return;
      }

      setDisplayedVideoSizeBytes(uploadResult.uploadedFileSizeBytes);

      setAnalysisVideoId(uploadResult.videoId);
      setAnalysisStatus(uploadResult.status);
      const accessToken = await getFreshBackendAccessToken();
      if (!analysisRunIsCurrent(run)) {
        if (activeUploadedVideoRef.current?.videoId === uploadResult.videoId) {
          activeUploadedVideoRef.current = null;
          void cleanupUploadedVideoForAnalysis({
            videoId: uploadResult.videoId,
            storagePath: uploadResult.storagePath,
          });
        }
        return;
      }

      if (requiresQualityPreflight(videoSetup)) {
        failurePhase = 'quality_preflight';
        setStatusMessage('Checking recording quality...');
        const preflight = await measureSubmissionPhase('quality_check', () => runVideoQualityPreflight(
          uploadResult.videoId,
          accessToken,
          run.controller.signal
        ));
        if (!analysisRunIsCurrent(run)) {
          if (activeUploadedVideoRef.current?.videoId === uploadResult.videoId) {
            activeUploadedVideoRef.current = null;
            void cleanupUploadedVideoForAnalysis({
              videoId: uploadResult.videoId,
              storagePath: uploadResult.storagePath,
            });
          }
          return;
        }

        setQualityPreflight(preflight);
        const preflightDecision = getQualityPreflightQueueDecision(preflight, {
          advisoryOnly: true,
        });
        if (preflightDecision.mustReplaceVideo) {
          setStatusMessage('Cleaning up blocked upload...');
          await cleanupUploadedVideoForAnalysis({
            videoId: uploadResult.videoId,
            storagePath: uploadResult.storagePath,
          });
          uploadedVideo = null;
          activeUploadedVideoRef.current = null;
          if (!analysisRunIsCurrent(run)) {
            return;
          }
          setAnalysisVideoId(null);
          setAnalysisStatus(null);
          setStatusMessage(null);
          analysisStartInFlightRef.current = false;
          activeAnalysisRunRef.current = null;
          setAnalysisRunning(false);
          return;
        }

        if (preflightDecision.needsConfirmation) {
          uploadedVideo = null;
          activeUploadedVideoRef.current = null;
          rememberPendingQualityUpload(uploadResult);
          setStatusMessage(null);
          analysisStartInFlightRef.current = false;
          activeAnalysisRunRef.current = null;
          setAnalysisRunning(false);
          return;
        }
      }

      setStatusMessage('Starting analysis...');
      failurePhase = 'queue_analysis';
      console.log('[analysis] starting backend analysis', uploadResult.videoId);
      const queuedResponse = await measureSubmissionPhase('queue_submission', () => triggerVideoAnalysis(
        uploadResult.videoId,
        accessToken,
        run.controller.signal
      ));
      if (!analysisRunIsCurrent(run)) {
        if (activeUploadedVideoRef.current?.videoId === uploadResult.videoId) {
          activeUploadedVideoRef.current = null;
          void cleanupUploadedVideoForAnalysis({
            videoId: uploadResult.videoId,
            storagePath: uploadResult.storagePath,
          });
        }
        return;
      }
      analysisQueuedForVideoRef.current = uploadResult.videoId;
      activeUploadedVideoRef.current = null;
      uploadedVideo = null;
      rememberPendingQualityUpload(null);
      setAnalysisVideoId(uploadResult.videoId);
      setAnalysisStatus(queuedResponse.status);
      analysisStartInFlightRef.current = false;
      activeAnalysisRunRef.current = null;
      await handoffToQueuedAnalysis({
        videoId: uploadResult.videoId,
        jobId: queuedResponse.job_id,
        status: queuedResponse.status,
      });
    } catch (error) {
      if (!analysisRunIsCurrent(run)) {
        if (uploadedVideo && activeUploadedVideoRef.current?.videoId === uploadedVideo.videoId) {
          activeUploadedVideoRef.current = null;
          void cleanupUploadedVideoForAnalysis({
            videoId: uploadedVideo.videoId,
            storagePath: uploadedVideo.storagePath,
          });
        }
        return;
      }
      const message = error instanceof Error ? error.message : 'Unable to upload and analyze this video.';
      const triggerFailedAfterUpload = Boolean(uploadedVideo);

      if (__DEV__) {
        console.warn('[analysis] upload or queue failed', {
          phase: failurePhase,
          videoId: uploadedVideo?.videoId ?? null,
          error,
        });
      }

      if (uploadedVideo) {
        // Clean up storage if analysis could not be queued.
        setStatusMessage('Cleaning up upload...');
        await cleanupUploadedVideoForAnalysis({
          videoId: uploadedVideo.videoId,
          storagePath: uploadedVideo.storagePath,
        });
        activeUploadedVideoRef.current = null;
        if (!analysisRunIsCurrent(run)) {
          return;
        }
        setAnalysisVideoId(null);
        setAnalysisStatus(null);
        if (mobileUploadFlow) {
          setQualityPreflight(null);
        }
      }

      setStatusMessage(null);
      setErrorMessage(
        triggerFailedAfterUpload
          ? isBackendAuthError(error)
            ? backendAuthRecoveryMessage()
            : getVideoSubmissionFailureMessage(failurePhase, message)
          : message.includes('row-level security policy')
          ? `${message}. Apply the latest videos RLS migration to your Supabase project.`
          : message
      );
      analysisStartInFlightRef.current = false;
      activeAnalysisRunRef.current = null;
      setAnalysisRunning(false);
    } finally {
      if (analysisRunIsCurrent(run)) {
        setUploading(false);
      }
    }
  };

  const handleContinueAfterQualityWarning = async () => {
    const pendingUpload = pendingQualityUploadRef.current;
    if (!pendingUpload || analysisStartInFlightRef.current || analysisRunning || !user) {
      return;
    }

    setErrorMessage(null);
    setQualityAdvisoryAcknowledged(true);
    setStatusMessage('Starting analysis with quality warnings...');
    setAnalysisRunning(true);
    analysisStartInFlightRef.current = true;
    const run = createAnalysisRun(analysisRunGenerationRef.current);
    analysisRunGenerationRef.current = run.generation;
    activeAnalysisRunRef.current = run;
    activeUploadedVideoRef.current = pendingUpload;

    try {
      const accessToken = await getFreshBackendAccessToken();
      if (!analysisRunIsCurrent(run)) {
        if (activeUploadedVideoRef.current?.videoId === pendingUpload.videoId) {
          activeUploadedVideoRef.current = null;
          void cleanupUploadedVideoForAnalysis({
            videoId: pendingUpload.videoId,
            storagePath: pendingUpload.storagePath,
          });
          rememberPendingQualityUpload(null);
        }
        return;
      }
      const queuedResponse = await measureSubmissionPhase('queue_submission', () => triggerVideoAnalysis(
        pendingUpload.videoId,
        accessToken,
        run.controller.signal
      ));
      if (!analysisRunIsCurrent(run)) {
        if (activeUploadedVideoRef.current?.videoId === pendingUpload.videoId) {
          activeUploadedVideoRef.current = null;
          void cleanupUploadedVideoForAnalysis({
            videoId: pendingUpload.videoId,
            storagePath: pendingUpload.storagePath,
          });
          rememberPendingQualityUpload(null);
        }
        return;
      }
      analysisQueuedForVideoRef.current = pendingUpload.videoId;
      activeUploadedVideoRef.current = null;
      rememberPendingQualityUpload(null);
      setAnalysisVideoId(pendingUpload.videoId);
      setAnalysisStatus(queuedResponse.status);
      analysisStartInFlightRef.current = false;
      activeAnalysisRunRef.current = null;
      await handoffToQueuedAnalysis({
        videoId: pendingUpload.videoId,
        jobId: queuedResponse.job_id,
        status: queuedResponse.status,
      });
    } catch (error) {
      if (!analysisRunIsCurrent(run)) {
        if (activeUploadedVideoRef.current?.videoId === pendingUpload.videoId) {
          activeUploadedVideoRef.current = null;
          void cleanupUploadedVideoForAnalysis({
            videoId: pendingUpload.videoId,
            storagePath: pendingUpload.storagePath,
          });
          rememberPendingQualityUpload(null);
        }
        return;
      }
      setStatusMessage('Cleaning up upload...');
      await cleanupUploadedVideoForAnalysis({
        videoId: pendingUpload.videoId,
        storagePath: pendingUpload.storagePath,
      });
      activeUploadedVideoRef.current = null;
      rememberPendingQualityUpload(null);
      setAnalysisVideoId(null);
      setAnalysisStatus(null);
      setStatusMessage(null);
      setErrorMessage(
        isBackendAuthError(error)
          ? backendAuthRecoveryMessage()
          : 'Analysis could not start. The upload was cleaned up; please try again.'
      );
      analysisStartInFlightRef.current = false;
      activeAnalysisRunRef.current = null;
      setAnalysisRunning(false);
    }
  };

  const launchPicker = async () => {
    // The picker is guarded so it cannot open twice.
    if (pickerOpen || uploading) {
      return;
    }

    setPickerOpen(true);

    try {
      const result = await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ['videos'],
        allowsEditing: false,
        quality: 1,
        ...(Platform.OS === 'ios'
          ? {
              videoExportPreset: ImagePicker.VideoExportPreset.H264_1280x720,
            }
          : {}),
      });

      if (result.canceled) {
        return;
      }

      const nextAsset = result.assets[0];

      if (nextAsset) {
        handleSelectedVideo(nextAsset);
      }
    } finally {
      setPickerOpen(false);
    }
  };

  const launchCamera = async () => {
    if (isWeb) {
      onRecordVideoPress?.();
      return;
    }

    if (pickerOpen || uploading) {
      return;
    }

    setPickerOpen(true);

    try {
      const result = await ImagePicker.launchCameraAsync({
        mediaTypes: ['videos'],
        allowsEditing: true,
        quality: 1,
        videoMaxDuration: 0,
        cameraType: ImagePicker.CameraType.back,
        ...(Platform.OS === 'ios'
          ? {
              videoExportPreset: ImagePicker.VideoExportPreset.H264_1280x720,
              videoQuality: ImagePicker.UIImagePickerControllerQualityType.High,
            }
          : {}),
      });

      if (result.canceled) {
        return;
      }

      const nextAsset = result.assets[0];

      if (nextAsset) {
        handleSelectedVideo(nextAsset);
      }
    } finally {
      setPickerOpen(false);
    }
  };

  const promptForSettings = () => {
    // Fall back to settings when the app cannot prompt again.
    Alert.alert(
      'Camera roll access needed',
      'Peso needs access to your camera roll to upload videos.',
      [
        {
          text: 'Accept',
          onPress: () => {
            void requestPermission(true);
          },
        },
        {
          text: 'Settings',
          onPress: () => {
            void Linking.openSettings();
          },
        },
      ],
      { cancelable: true }
    );
  };

  const promptForCameraSettings = () => {
    Alert.alert(
      'Camera access needed',
      'Peso needs camera access to record lift videos.',
      [
        {
          text: 'Accept',
          onPress: () => {
            void requestCameraPermission(true);
          },
        },
        {
          text: 'Settings',
          onPress: () => {
            void Linking.openSettings();
          },
        },
      ],
      { cancelable: true }
    );
  };

  const syncPermissionStatus = async () => {
    // Keep the cached gallery permission in sync with the OS.
    const currentPermission = await ImagePicker.getMediaLibraryPermissionsAsync();
    setPermissionStatus(currentPermission.status);
    return currentPermission;
  };

  const syncCameraPermissionStatus = async () => {
    const currentPermission = await ImagePicker.getCameraPermissionsAsync();
    setCameraPermissionStatus(currentPermission.status);
    return currentPermission;
  };

  const requestPermission = async (forcePrompt = false) => {
    // Web bypasses permissions because the browser owns file access.
    if (isWeb) {
      await launchPicker();
      return;
    }

    const currentPermission = await syncPermissionStatus();

    if (currentPermission.granted) {
      await launchPicker();
      return;
    }

    if (currentPermission.canAskAgain || forcePrompt) {
      const requestedPermission = await ImagePicker.requestMediaLibraryPermissionsAsync();
      setPermissionStatus(requestedPermission.status);

      if (requestedPermission.granted) {
        await launchPicker();
        return;
      }
    }

    if (!isWeb) {
      promptForSettings();
    }
  };

  const requestCameraPermission = async (forcePrompt = false) => {
    if (isWeb) {
      onRecordVideoPress?.();
      return;
    }

    const currentPermission = await syncCameraPermissionStatus();

    if (currentPermission.granted) {
      await launchCamera();
      return;
    }

    if (currentPermission.canAskAgain || forcePrompt) {
      const requestedPermission = await ImagePicker.requestCameraPermissionsAsync();
      setCameraPermissionStatus(requestedPermission.status);

      if (requestedPermission.granted) {
        await launchCamera();
        return;
      }
    }

    if (!isWeb) {
      promptForCameraSettings();
    }
  };

  useEffect(() => {
    // Emit a warning if native compression is being tested in Expo Go.
    if (__DEV__ && Platform.OS === 'ios' && Constants.appOwnership === AppOwnership.Expo) {
      console.warn(
        '[UploadVideoScreen] Video compression requires a native iOS build. Expo Go will not support react-native-compressor. Rebuild with `npx expo run:ios`.'
      );
    }
  }, []);

  useEffect(() => {
    // Read the current permission once when the screen mounts.
    void syncPermissionStatus();
    void syncCameraPermissionStatus();
  }, []);

  useEffect(() => () => {
    const run = activeAnalysisRunRef.current;
    if (run) {
      analysisRunGenerationRef.current = cancelAnalysisRun(analysisRunGenerationRef.current, run);
      activeAnalysisRunRef.current = null;
    }
    const activeUpload = activeUploadedVideoRef.current;
    const pendingUpload = pendingQualityUploadRef.current;
    activeUploadedVideoRef.current = null;
    pendingQualityUploadRef.current = null;
    const uploadToClean = activeUpload ?? pendingUpload;
    if (uploadToClean) {
      void cleanupUploadedVideoForAnalysis({
        videoId: uploadToClean.videoId,
        storagePath: uploadToClean.storagePath,
      });
    }
  }, []);

  useEffect(() => {
    // Generate a thumbnail for the selected clip when possible.
    if (!selectedVideo?.uri) {
      setThumbnailUri(null);
      return;
    }

    let active = true;
    setThumbnailUri(null);

    const generateThumbnail = async () => {
      try {
        const time = typeof selectedVideo.duration === 'number'
          ? Math.max(0, Math.min(selectedVideo.duration / 3, 1500))
          : 1000;
        const thumbnail = await createLocalVideoThumbnail(selectedVideo.uri, {
          timeMs: time,
          quality: 0.7,
        });

        if (!active) {
          return;
        }

        setThumbnailUri(thumbnail);
      } catch (error) {
        if (__DEV__) {
          console.warn('Unable to generate selected video thumbnail.', {
            platform: Platform.OS,
            uriScheme: getUriScheme(selectedVideo.uri),
            error,
          });
        }

        if (active) {
          setThumbnailUri(null);
        }
      }
    };

    void generateThumbnail();

    return () => {
      active = false;
    };
  }, [selectedVideo]);

  useEffect(() => {
    // Poll until the backend reports a final analysis state.
    if (!analysisVideoId || !user) {
      return;
    }

    if (analysisStatus === 'failed') {
      return;
    }

    if (analysisStatus === 'completed' && analysisResult) {
      return;
    }

    const run = activeAnalysisRunRef.current;
    if (!run || !analysisRunIsCurrent(run)) {
      return;
    }
    let active = true;
    const isCurrentPoll = () => active && analysisRunIsCurrent(run);

    const poll = async () => {
      if (analysisPollInFlightRef.current) {
        return;
      }

      analysisPollInFlightRef.current = true;
      try {
        const accessToken = await getFreshBackendAccessToken();
        if (!isCurrentPoll()) {
          return;
        }
        const statusResponse = await fetchVideoStatus(
          analysisVideoId,
          accessToken,
          run.controller.signal
        );

        if (!isCurrentPoll()) {
          return;
        }

        if (statusResponse.status === 'failed') {
          analysisStartInFlightRef.current = false;
          analysisQueuedForVideoRef.current = null;
          activeAnalysisRunRef.current = null;
          setAnalysisRunning(false);
          setAnalysisStatus((current) => current === 'failed' ? current : 'failed');
          setStatusMessage(null);
          setErrorMessage('Analysis failed. Check the backend logs and try another upload.');
          return;
        }

        if (statusResponse.status === 'completed') {
          try {
            const analysisAccessToken = await getFreshBackendAccessToken();
            if (!isCurrentPoll()) {
              return;
            }
            const analysisResponse = await fetchAnalysisResult(
              analysisVideoId,
              analysisAccessToken,
              run.controller.signal
            );

            if (!isCurrentPoll()) {
              return;
            }

            analysisStartInFlightRef.current = false;
            analysisQueuedForVideoRef.current = null;
            activeAnalysisRunRef.current = null;
            setAnalysisRunning(false);
            setAnalysisStatus((current) => current === 'completed' ? current : 'completed');
            setAnalysisResult(analysisResponse.result_json);
          } catch (error) {
            if (__DEV__) {
              console.warn('Analysis result not ready yet.', error);
            }
          }
          return;
        }

        setAnalysisStatus((current) => current === statusResponse.status ? current : statusResponse.status);
      } catch (error) {
        if (!isCurrentPoll()) {
          return;
        }
        if (__DEV__) {
          console.warn('Polling video analysis status failed.', error);
        }

        if (isBackendAuthError(error)) {
          analysisStartInFlightRef.current = false;
          analysisQueuedForVideoRef.current = null;
          activeAnalysisRunRef.current = null;
          setAnalysisRunning(false);
          setStatusMessage(null);
          setErrorMessage('Your sign-in session expired while checking analysis status. Sign in again and reopen the upload.');
        }
      } finally {
        if (isCurrentPoll()) {
          analysisPollInFlightRef.current = false;
        }
      }
    };

    void poll();
    const intervalId = setInterval(() => {
      void poll();
    }, 4000);

    return () => {
      active = false;
      analysisPollInFlightRef.current = false;
      clearInterval(intervalId);
    };
  }, [analysisResult, analysisStatus, analysisVideoId, user]);

  const handleModalContinue = async (selection: VideoSetupSelection) => {
    // Persist the exercise and view selection before upload starts.
    const setupChanged = videoSetup?.exercise !== selection.exercise || videoSetup?.angle !== selection.angle;
    if (setupChanged) {
      await discardPendingQualityUpload();
      setQualityPreflight(null);
    }
    setVideoSetup(selection);
    if (setupChanged) {
      setTrackingSetup(null);
      setTrackingDetailsExpanded(false);
      setRemovePinsDialogVisible(false);
    }
    setSetupModalVisible(false);
    setErrorMessage(null);
    setStatusMessage(null);

    if (!selectedVideo) {
      if (sourceMode === 'camera') {
        await requestCameraPermission(true);
      } else {
        await requestPermission(true);
      }
    }
  };

  const handleModalCancel = () => {
    if (onBack) {
      onBack();
      return;
    }

    setSetupModalVisible(false);
  };

  const handlePickVideoPress = async () => {
    // Permissions are requested only when the user explicitly taps upload.
    if (uploading) {
      return;
    }

    await discardPendingQualityUpload();

    if (permissionStatus === 'granted') {
      await launchPicker();
      return;
    }

    await requestPermission(true);
  };

  const handleRecordVideoPress = async () => {
    if (uploading) {
      return;
    }

    await discardPendingQualityUpload();

    if (isWeb) {
      onRecordVideoPress?.();
      return;
    }

    if (cameraPermissionStatus === 'granted') {
      await launchCamera();
      return;
    }

    await requestCameraPermission(true);
  };

  const handleEditSetupPress = async () => {
    await discardPendingQualityUpload();
    setSetupModalVisible(true);
  };

  const handleBackPress = async () => {
    await discardPendingQualityUpload();
    onBack?.();
  };

  const resolvedVideoName =
    selectedVideo?.fileName ?? selectedVideo?.uri.split('/').pop() ?? 'Selected video';
  const resolvedFileSize = formatFileSize(displayedVideoSizeBytes ?? selectedVideo?.fileSize);
  const inlineMessage = errorMessage ?? statusMessage;
  const isCameraMode = sourceMode === 'camera';
  const screenTitle = isCameraMode ? (isWeb ? 'Review Recording' : 'Record Video') : 'Upload Video';
  const screenCopy = isCameraMode
    ? isWeb
      ? 'Confirm the exercise and camera angle, then start analysis.'
      : 'Confirm the exercise and camera angle, then record and trim your lift.'
    : 'Confirm the exercise and camera angle, then select a video from your camera roll.';
  const chooseVideoLabel = isCameraMode ? 'Record Video' : 'Choose Video';
  const changeVideoLabel = isCameraMode ? 'Record Again' : 'Choose Another Video';
  const diagnostics = analysisResult?.diagnostics;
  const videoQualityRows = diagnostics
    ? [
        ['Overall quality', formatPercent(diagnostics.quality_score)],
        ['Pose coverage', formatPercent(diagnostics.pose_coverage)],
        ['Lower body visibility', formatPercent(diagnostics.lower_body_visibility)],
        ['Side-view confidence', formatPercent(diagnostics.side_view_score)],
        [
          'Squat motion signal',
          typeof diagnostics.rep_detection?.motion_amplitude === 'number'
            ? diagnostics.rep_detection.motion_amplitude.toFixed(2)
            : null,
        ],
      ].filter((row): row is [string, string] => Boolean(row[1]))
    : [];
  const canStartAnalysis =
    // Only a fully configured, idle upload can be sent to analysis.
    Boolean(selectedVideo && setupSupported) &&
    !uploading &&
    !analysisRunning &&
    !isAnalysisInProgress(analysisStatus) &&
    analysisStatus !== 'completed' &&
    !pendingQualityUpload;

  const handleScreenLayout = ({ nativeEvent }: LayoutChangeEvent) => {
    // Track the viewport so the setup modal can fit correctly.
    const { width, height } = nativeEvent.layout;

    if (width === screenLayout.width && height === screenLayout.height) {
      return;
    }

    setScreenLayout({ width, height });
  };

  const handleReviewDiscarded = () => {
    // Clearing the review screen resets the upload flow.
    cancelActiveAnalysis();
    analysisStartInFlightRef.current = false;
    analysisQueuedForVideoRef.current = null;
    analysisPollInFlightRef.current = false;
    setSelectedVideo(null);
    setResolvedVideoDurationMs(null);
    setTrackingSetup(null);
    setTrackingDetailsExpanded(false);
    setTrackingPinModalVisible(false);
    setRemovePinsDialogVisible(false);
    setAnalysisVideoId(null);
    setAnalysisStatus(null);
    setAnalysisResult(null);
    setErrorMessage(null);
    setStatusMessage(null);
    setQuotaWarningMessage(null);
    setQualityPreflight(null);
    setQualityAdvisoryAcknowledged(false);
    rememberPendingQualityUpload(null);
    setThumbnailUri(null);
    setDisplayedVideoSizeBytes(null);
  };

  const handleAnalysisReviewSaved = async (videoId: string) => {
    if (onAnalysisSaved) {
      await onAnalysisSaved(videoId);
      return;
    }

    if (onBack) {
      onBack();
      return;
    }

    handleReviewDiscarded();
  };

  if (analysisResult && selectedVideo) {
    return (
      <AnalysisReviewScreen
        videoUri={selectedVideo.uri}
        result={analysisResult}
        qualityAdvisoryAcknowledged={qualityAdvisoryAcknowledged}
        onDiscarded={handleReviewDiscarded}
        onSaved={handleAnalysisReviewSaved}
      />
    );
  }

  return (
    <SafeAreaView style={styles.safeArea} onLayout={handleScreenLayout}>
      <VideoSetupModal
        visible={setupModalVisible}
        initialSelection={videoSetup}
        isSelectionSupported={isSelectionSupported}
        unsupportedSelectionMessage={unsupportedSelectionMessage}
        availableWidth={screenLayout.width || undefined}
        availableHeight={screenLayout.height || undefined}
        onContinue={(selection) => {
          void handleModalContinue(selection);
        }}
        onCancel={handleModalCancel}
      />
      <ConfirmationDialog
        visible={removePinsDialogVisible}
        title="Remove saved pins?"
        message="This video will use automatic tracking unless you place the pins again."
        confirmLabel="Remove Pins"
        destructive
        onConfirm={() => {
          setTrackingSetup(null);
          setRemovePinsDialogVisible(false);
          setErrorMessage(null);
          setStatusMessage(null);
        }}
        onCancel={() => setRemovePinsDialogVisible(false)}
      />
      <ConfirmationDialog
        visible={Boolean(pendingQualityUpload && qualityPreflight)}
        title="Video quality warning"
        message={qualityPreflight
          ? `Tracking confidence: ${Math.round(qualityPreflight.overallConfidence * 100)}%. This video may produce less accurate pose and barbell tracking. Continue and review the results carefully, or choose another video.`
          : ''}
        confirmLabel="Continue to Analysis"
        cancelLabel="Choose Another Video"
        stackActions
        onConfirm={() => {
          void handleContinueAfterQualityWarning();
        }}
        onCancel={() => {
          void handlePickVideoPress();
        }}
      />
      {selectedVideo ? (
        <TrackingPinSetupModal
          visible={trackingPinModalVisible}
          videoUri={selectedVideo.uri}
          videoSize={{
            width: selectedVideo.width || 1080,
            height: selectedVideo.height || 1920,
          }}
          videoDurationMs={resolvedVideoDurationMs}
          initialSetup={trackingSetup}
          barbellTarget={trackingBarbellTarget(videoSetup)}
          pinNames={trackingPinNames(videoSetup)}
          cameraView={videoSetup?.angle === 'Front' ? 'front' : 'side'}
          onSave={(setup, durationMs) => {
            setTrackingSetup(setup);
            setResolvedVideoDurationMs(durationMs);
            setTrackingPinModalVisible(false);
          }}
          onCancel={() => setTrackingPinModalVisible(false)}
        />
      ) : null}

      <ScrollView
        style={styles.container}
        contentContainerStyle={[
          styles.scrollContent,
          selectedVideo && mobileUploadFlow ? styles.scrollContentWithStickyFooter : null,
        ]}
        keyboardShouldPersistTaps="handled"
      >
        <Button
          label="Back"
          testID="upload-back"
          onPress={() => {
            void handleBackPress();
          }}
          variant="secondary"
          style={styles.backButton}
        />

        <View style={styles.content}>
          <Ionicons
            name={isCameraMode ? 'videocam-outline' : 'cloud-upload-outline'}
            size={72}
            color={tokens.colors.textPrimary}
          />
          <Text style={styles.title}>{screenTitle}</Text>
          <Text style={styles.copy}>{screenCopy}</Text>

          {videoSetup ? (
            <View style={styles.summaryCard}>
              <Text style={styles.summaryTitle}>Selected setup</Text>
              <View style={styles.badgesRow}>
                <View style={styles.badge}>
                  <Text style={styles.badgeText}>{videoSetup.exercise}</Text>
                </View>
                <View style={styles.badge}>
                  <Text style={styles.badgeText}>{videoSetup.angle}</Text>
                </View>
              </View>
            </View>
          ) : null}

          <SideSquatRecordingGuide
            variant="essential"
            setup={videoSetup}
          />

          {selectedVideo ? (
            <View style={styles.videoCard}>
              <View style={styles.videoCardHeader}>
                <View style={styles.videoCardInfo}>
                  <Text style={styles.videoCardLabel}>Selected video</Text>
                  <Text style={styles.videoCardName}>{resolvedVideoName}</Text>
                  {resolvedFileSize ? <Text style={styles.videoCardMeta}>{resolvedFileSize}</Text> : null}
                  {analysisVideoId ? <Text style={styles.videoCardMeta}>Video ID: {analysisVideoId}</Text> : null}
                  {analysisStatus && !(analysisRunning && isAnalysisInProgress(analysisStatus)) ? (
                    <Text style={styles.statusText}>Status: {formatStatusLabel(analysisStatus)}</Text>
                  ) : null}
                </View>

                <View style={styles.thumbnailFrame}>
                  <SelectedVideoPreview
                    videoUri={selectedVideo.uri}
                    thumbnailUri={thumbnailUri}
                  />
                </View>
              </View>
            </View>
          ) : null}

          {selectedVideo && supportsPinAssistedTracking(videoSetup) ? (
            <View style={styles.trackingSetupSection}>
              <View style={[styles.trackingSplitButton, uploading && styles.trackingSplitButtonDisabled]}>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={trackingSetup ? 'Edit Pins' : 'Place Pins, optional'}
                  onPress={() => setTrackingPinModalVisible(true)}
                  disabled={uploading}
                  style={styles.trackingSplitMain}
                >
                  {trackingSetup ? (
                    <Ionicons name="checkmark-circle" size={20} color={tokens.colors.textPrimary} />
                  ) : null}
                  <Text style={styles.trackingSplitLabel}>
                    {trackingSetup ? 'Edit Pins' : 'Place Pins (Optional)'}
                  </Text>
                </Pressable>
                <View style={styles.trackingSplitDivider} />
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={trackingDetailsExpanded ? 'Hide pin details' : 'Show pin details'}
                  accessibilityState={{ expanded: trackingDetailsExpanded }}
                  onPress={() => setTrackingDetailsExpanded((value) => !value)}
                  disabled={uploading}
                  style={styles.trackingSplitToggle}
                >
                  <Ionicons
                    name={trackingDetailsExpanded ? 'chevron-up' : 'chevron-down'}
                    size={22}
                    color={tokens.colors.textPrimary}
                  />
                </Pressable>
              </View>
              {trackingDetailsExpanded ? (
                <View style={styles.trackingDetails}>
                  <Text style={styles.trackingSetupDescription}>
                    {videoSetup?.angle === 'Front' && isLegacySquat(videoSetup.exercise)
                      ? 'Place any visible left or right body pins on one clear frame. Knees and ankles come first; hips and shoulders are optional.'
                      : 'Place any visible pins on one clear frame to help the pose and barbell trackers stay locked on you.'}
                  </Text>
                  <Text style={styles.accuracyDisclaimer}>
                    {videoSetup?.angle === 'Front' && isLegacySquat(videoSetup.exercise)
                      ? 'Automatic tracking may be less accurate when knees or ankles are obscured.'
                      : 'Automatic tracking may be less accurate when joints or the barbell are obscured.'}
                  </Text>
                  {trackingSetup ? (
                    <Pressable
                      accessibilityRole="button"
                      onPress={() => setRemovePinsDialogVisible(true)}
                      disabled={uploading}
                      style={styles.removePinsButton}
                    >
                      <Text style={styles.removePinsText}>Remove saved pins</Text>
                    </Pressable>
                  ) : null}
                </View>
              ) : null}
            </View>
          ) : null}

          {isWeb && !mobileUploadFlow && selectedVideo ? (
            <View style={styles.actions}>
              <Button
                label={changeVideoLabel}
                onPress={sourceMode === 'camera' ? handleRecordVideoPress : handlePickVideoPress}
                disabled={uploading}
                variant="secondary"
                style={styles.primaryAction}
              />
              <Button
                label="Edit Video Setup"
                onPress={() => {
                  void handleEditSetupPress();
                }}
                disabled={uploading}
                variant="secondary"
                style={styles.primaryAction}
              />
              {canStartAnalysis ? (
                <Button
                  label="Start Analysis"
                  onPress={() => {
                    void handleStartAnalysis();
                  }}
                  style={styles.primaryAction}
                />
              ) : null}
            </View>
          ) : null}

          {quotaWarningMessage ? (
            <Text style={styles.quotaWarningText}>{quotaWarningMessage}</Text>
          ) : null}

          {inlineMessage && !analysisRunning ? (
            <Text style={errorMessage ? styles.errorText : styles.inlineStatusText}>{inlineMessage}</Text>
          ) : null}

          {analysisResult ? (
            // The result card summarizes the completed backend response.
            <View style={styles.resultCard}>
              <Text style={styles.summaryTitle}>Analysis result</Text>
              <Text style={styles.resultHeadline}>
                {analysisResult.analysis_limited ? 'Limited analysis' : `${analysisResult.rep_count} reps detected`}
              </Text>

              {analysisResult.summary_flags.length > 0 ? (
                <View style={styles.resultSection}>
                  <Text style={styles.resultLabel}>Summary flags</Text>
                  {analysisResult.summary_flags.map((flag) => (
                    <Text key={flag} style={styles.resultText}>
                      {formatFlagLabel(flag)}
                    </Text>
                  ))}
                </View>
              ) : null}

              {analysisResult.coach_feedback.length > 0 ? (
                <View style={styles.resultSection}>
                  <Text style={styles.resultLabel}>Coach feedback</Text>
                  {analysisResult.coach_feedback.map((feedback) => (
                    <Text key={feedback} style={styles.resultText}>
                      {feedback}
                    </Text>
                  ))}
                </View>
              ) : null}

              {videoQualityRows.length > 0 ? (
                <View style={styles.resultSection}>
                  <Text style={styles.resultLabel}>Video quality</Text>
                  {videoQualityRows.map(([label, value]) => (
                    <Text key={label} style={styles.resultText}>
                      {label}: {value}
                    </Text>
                  ))}
                  {diagnostics?.quality_flags?.length ? (
                    <Text style={styles.resultMutedText}>
                      Flags: {diagnostics.quality_flags.map(formatFlagLabel).join(', ')}
                    </Text>
                  ) : null}
                </View>
              ) : null}

              {analysisResult.reps.length > 0 ? (
                <View style={styles.resultSection}>
                  <Text style={styles.resultLabel}>Per-rep highlights</Text>
                  {analysisResult.reps.map((rep) => (
                    <Text key={rep.rep_index} style={styles.resultText}>
                      {typeof rep.depth_score === 'number' && typeof rep.torso_angle_change === 'number'
                        ? `Rep ${rep.rep_index}: depth ${rep.depth_score.toFixed(2)}, torso change ${rep.torso_angle_change.toFixed(1)}°`
                        : `Rep ${rep.rep_index}: front tracking confidence ${Math.round((rep.confidence ?? 0) * 100)}%`}
                    </Text>
                  ))}
                </View>
              ) : null}
            </View>
          ) : null}

          {!selectedVideo ? (
            <View style={styles.actions}>
              <Button
                label={chooseVideoLabel}
                testID="upload-choose-video"
                onPress={sourceMode === 'camera' ? handleRecordVideoPress : handlePickVideoPress}
                disabled={uploading}
                variant="secondary"
                style={styles.primaryAction}
              />
              <Button
                label={videoSetup ? 'Edit Video Setup' : 'Open Video Setup'}
                testID="upload-video-setup"
                onPress={() => setSetupModalVisible(true)}
                disabled={uploading}
                variant="secondary"
                style={styles.primaryAction}
              />
            </View>
          ) : null}
        </View>
      </ScrollView>
      {mobileUploadFlow && selectedVideo ? (
        <View style={styles.stickyActions}>
          <View style={styles.stickySecondaryRow}>
            <Button
              label="Change Video"
              onPress={sourceMode === 'camera' ? handleRecordVideoPress : handlePickVideoPress}
              disabled={uploading || analysisRunning}
              variant="secondary"
              style={styles.stickySecondaryAction}
            />
            <Button
              label="Edit Setup"
              onPress={() => {
                void handleEditSetupPress();
              }}
              disabled={uploading || analysisRunning}
              variant="secondary"
              style={styles.stickySecondaryAction}
            />
          </View>
          <Button
            label="Start Analysis"
            testID="upload-start-analysis"
            onPress={() => {
              if (pendingQualityUpload) {
                void handleContinueAfterQualityWarning();
                return;
              }
              void handleStartAnalysis();
            }}
            disabled={!canStartAnalysis}
            style={styles.stickyPrimaryAction}
          />
        </View>
      ) : null}
      <Modal
        visible={analysisRunning}
        transparent
        animationType="fade"
        statusBarTranslucent
        onRequestClose={cancelActiveAnalysis}
      >
        <View
          accessibilityViewIsModal
          accessibilityLabel="Video analysis in progress"
          style={styles.analysisOverlay}
        >
          <View style={styles.analysisPanel}>
            <ActivityIndicator size="large" color={tokens.colors.brand} />
            <Text style={styles.analysisOverlayTitle}>
              {uploading ? statusMessage ?? 'Preparing video…' : 'Analyzing video…'}
            </Text>
            <Text style={styles.analysisOverlayHelper}>
              {uploading
                ? statusMessage?.includes('Uploading')
                  ? 'Sending your video securely. Keep this page open until it is queued.'
                  : statusMessage?.includes('Verifying')
                    ? 'Checking that the video is readable and within the supported limits.'
                    : statusMessage?.includes('quality support')
                      ? 'Confirming that recording quality checks are available.'
                    : statusMessage?.includes('quality')
                      ? 'Checking sampled frames for camera angle, visibility, and recording quality.'
                      : 'Preparing your video for the analysis queue.'
                : 'We’re processing your lift. This may take a minute.'}
            </Text>
            <Button
              label="Cancel"
              onPress={cancelActiveAnalysis}
              variant="secondary"
              style={styles.analysisCancelButton}
            />
          </View>
        </View>
      </Modal>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#000',
    position: 'relative',
  },
  container: {
    flex: 1,
    backgroundColor: '#000',
  },
  scrollContent: {
    flexGrow: 1,
    paddingHorizontal: 16,
    paddingBottom: 56,
  },
  scrollContentWithStickyFooter: {
    paddingBottom: 164,
  },
  backButton: {
    width: 80,
    minHeight: 36,
    alignSelf: 'flex-start',
    marginTop: 12,
    borderRadius: 8,
    paddingHorizontal: 14,
    paddingVertical: 8,
  },
  content: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'flex-start',
    paddingHorizontal: 28,
    paddingTop: 44,
    paddingBottom: 32,
  },
  title: {
    marginTop: 22,
    color: tokens.colors.textPrimary,
    fontSize: 26,
    lineHeight: 32,
    fontWeight: '700',
    textAlign: 'center',
  },
  copy: {
    marginTop: 18,
    color: '#E6E6E6',
    fontSize: 16,
    lineHeight: 25,
    fontWeight: '500',
    textAlign: 'center',
    maxWidth: 292,
  },
  summaryCard: {
    width: '100%',
    marginTop: 26,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: tokens.colors.inputBorder,
    backgroundColor: '#12161D',
    paddingHorizontal: 18,
    paddingVertical: 18,
    gap: 14,
  },
  summaryTitle: {
    color: tokens.colors.textMuted,
    fontSize: 13,
    lineHeight: 18,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
  },
  badgesRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 10,
  },
  badge: {
    borderRadius: 999,
    backgroundColor: '#1A2432',
    paddingHorizontal: 14,
    paddingVertical: 8,
  },
  badgeText: {
    color: tokens.colors.textPrimary,
    fontSize: 14,
    lineHeight: 18,
    fontWeight: '600',
  },
  videoCard: {
    width: '100%',
    marginTop: 16,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: tokens.colors.inputBorder,
    backgroundColor: '#0F1218',
    paddingHorizontal: 18,
    paddingVertical: 16,
  },
  videoCardHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 14,
  },
  videoCardInfo: {
    flex: 1,
    gap: 6,
  },
  videoCardLabel: {
    color: tokens.colors.textMuted,
    fontSize: 13,
    lineHeight: 18,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
  },
  videoCardName: {
    color: tokens.colors.textPrimary,
    fontSize: 16,
    lineHeight: 22,
    fontWeight: '600',
  },
  videoCardMeta: {
    color: tokens.colors.textMuted,
    fontSize: 14,
    lineHeight: 20,
  },
  statusText: {
    color: tokens.colors.textPrimary,
    fontSize: 14,
    lineHeight: 20,
    fontWeight: '600',
    marginTop: 4,
  },
  thumbnailFrame: {
    width: 88,
    height: 88,
    borderRadius: 14,
    overflow: 'hidden',
    borderWidth: 1,
    borderColor: tokens.colors.inputBorder,
    backgroundColor: '#151A22',
    flexShrink: 0,
  },
  trackingSetupSection: {
    width: '100%',
    marginTop: 16,
    gap: 10,
  },
  trackingSplitButton: {
    width: '100%',
    minHeight: 52,
    flexDirection: 'row',
    alignItems: 'stretch',
    borderRadius: tokens.radii.button,
    backgroundColor: tokens.colors.secondarySurface,
    borderWidth: 1,
    borderColor: tokens.colors.secondaryBorder,
    overflow: 'hidden',
  },
  trackingSplitButtonDisabled: { opacity: 0.6 },
  trackingSplitMain: {
    flex: 1,
    minWidth: 0,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
  trackingSplitLabel: {
    color: tokens.colors.textPrimary,
    fontSize: 16,
    lineHeight: 22,
    fontWeight: '600',
    textAlign: 'center',
  },
  trackingSplitDivider: {
    width: StyleSheet.hairlineWidth,
    backgroundColor: tokens.colors.secondaryBorder,
    marginVertical: 9,
  },
  trackingSplitToggle: {
    width: 52,
    alignItems: 'center',
    justifyContent: 'center',
  },
  trackingDetails: {
    borderRadius: 14,
    borderWidth: 1,
    borderColor: tokens.colors.inputBorder,
    backgroundColor: '#12161D',
    paddingHorizontal: 16,
    paddingVertical: 14,
    gap: 10,
  },
  trackingSetupDescription: {
    color: tokens.colors.textMuted,
    fontSize: 13,
    lineHeight: 19,
  },
  accuracyDisclaimer: {
    color: tokens.colors.textMuted,
    fontSize: 12,
    lineHeight: 17,
  },
  removePinsButton: {
    alignSelf: 'flex-start',
    paddingVertical: 4,
  },
  removePinsText: {
    color: '#FF9A9A',
    fontSize: 13,
    lineHeight: 18,
    fontWeight: '600',
  },
  errorText: {
    width: '100%',
    marginTop: 16,
    color: '#FF8A8A',
    fontSize: 14,
    lineHeight: 20,
  },
  inlineStatusText: {
    width: '100%',
    marginTop: 16,
    color: tokens.colors.textMuted,
    fontSize: 14,
    lineHeight: 20,
  },
  analysisOverlay: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(0, 0, 0, 0.58)',
    paddingHorizontal: 24,
  },
  analysisPanel: {
    width: '100%',
    maxWidth: 360,
    alignItems: 'center',
    borderRadius: 18,
    borderWidth: 1,
    borderColor: tokens.colors.secondaryBorder,
    backgroundColor: '#0F141C',
    paddingHorizontal: 24,
    paddingVertical: 28,
  },
  analysisOverlayTitle: {
    marginTop: 18,
    color: tokens.colors.textPrimary,
    fontSize: 20,
    lineHeight: 26,
    fontWeight: '700',
    textAlign: 'center',
  },
  analysisOverlayHelper: {
    marginTop: 8,
    color: tokens.colors.textMuted,
    fontSize: 14,
    lineHeight: 21,
    textAlign: 'center',
  },
  analysisCancelButton: {
    width: '100%',
    marginTop: 22,
  },
  quotaWarningText: {
    width: '100%',
    marginTop: 16,
    color: '#F4C66A',
    fontSize: 14,
    lineHeight: 20,
  },
  resultCard: {
    width: '100%',
    marginTop: 18,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: tokens.colors.inputBorder,
    backgroundColor: '#12161D',
    paddingHorizontal: 18,
    paddingVertical: 18,
    gap: 12,
  },
  resultHeadline: {
    color: tokens.colors.textPrimary,
    fontSize: 18,
    lineHeight: 24,
    fontWeight: '700',
  },
  resultSection: {
    gap: 6,
  },
  resultLabel: {
    color: tokens.colors.textMuted,
    fontSize: 13,
    lineHeight: 18,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
  },
  resultText: {
    color: tokens.colors.textPrimary,
    fontSize: 14,
    lineHeight: 20,
  },
  resultMutedText: {
    color: tokens.colors.textMuted,
    fontSize: 13,
    lineHeight: 19,
  },
  actions: {
    width: '100%',
    marginTop: 14,
    gap: 12,
  },
  primaryAction: {
    width: '100%',
  },
  stickyActions: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    gap: 8,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: tokens.colors.secondaryBorder,
    backgroundColor: '#080B10',
    paddingHorizontal: 16,
    paddingTop: 10,
    paddingBottom: 10,
  },
  stickySecondaryRow: {
    width: '100%',
    flexDirection: 'row',
    gap: 8,
  },
  stickySecondaryAction: {
    flex: 1,
    width: 'auto',
    minHeight: 38,
    paddingHorizontal: 10,
    paddingVertical: 7,
  },
  stickyPrimaryAction: {
    width: '100%',
    minHeight: 42,
    paddingVertical: 8,
  },
});
