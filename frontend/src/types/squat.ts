export interface LandmarkPoint {
  x: number;
  y: number;
  vis: number;
  in_frame: boolean;
  basis: "observed" | "estimated" | "unassessable";
}

export interface BarPoint {
  x: number | null;
  y: number | null;
  radius: number | null;
  basis: "observed" | "estimated" | "unassessable";
  confidence: number;
}

export interface FrameRecord {
  frame: number;
  t: number;
  detected: boolean;
  landmarks: Record<string, LandmarkPoint | null>;
  bar: BarPoint | null;
  angles: {
    torso_horizontal_deg?: number;
    thigh_below_parallel_deg?: number;
    knee_deg?: number;
  };
}

export interface RepTelemetry {
  rep_number: number;
  start_frame: number;
  start_timestamp_sec: number;
  bottom_frame: number;
  bottom_timestamp_sec: number;
  early_ascent_frame: number;
  end_frame: number;
  end_timestamp_sec: number;
  bottom_dwell_ms: number;
  bottom_keyframe: string;
  ascent_keyframe: string;
  metrics: Record<string, unknown>;
}

export interface Finding {
  criterion_id: string;
  criterion_name: string;
  source_citation: string;
  verdict: "meets_standard" | "does_not_meet_standard" | "cannot_assess";
  timestamp_sec: number;
  frame: number;
  observed_measurement: string;
  measurement_basis: "observed" | "estimated" | "unassessable";
  explanation: string;
  actionable_feedback: string;
  uncertainty_note: string;
}

export interface RepAssessment {
  rep_number: number;
  bottom_timestamp_sec: number;
  bottom_frame: number;
  findings: Finding[];
}

export interface AnalysisResult {
  job_id: string;
  video_url: string;
  cv_telemetry: {
    video_metadata: {
      width: number;
      height: number;
      source_fps: number;
      analyzed_frames: number;
      duration_sec: number;
    };
    camera_and_framing: {
      primary_side_facing_camera: string;
      facing_direction: string;
      view_quality: string;
      median_lr_spread_ratio: number;
      feet_visible_ratio: number;
      ref_midfoot_x: number | null;
      bar_tracking_source: string;
      plate_radius_norm: number | null;
      walkout_detected: boolean;
      rerack_detected: boolean;
    };
    repetitions: RepTelemetry[];
    frames: FrameRecord[];
  };
  assessment: {
    overall_summary: {
      headline: string;
      rep_count: number;
      summary_text: string;
      top_priorities: string[];
      uncertainty_and_limitations: string[];
    };
    side_view_limitations: Array<{
      criterion_id: string;
      criterion_name: string;
      source_citation: string;
      reason: string;
    }>;
    repetitions: RepAssessment[];
  };
  engine: {
    mode: string;
    provider: string;
    model: string;
    prompt_tokens?: number | null;
    output_tokens?: number | null;
    note?: string;
  };
}
