export interface Kpi {
  key: string;
  label: string;
  value: number;
  delta: number;
  icon: string;
  format?: string;
}

export interface CaseBrief {
  id: string;
  video_id: string;
  risk_score: number;
  confidence: number;
  category: string;
  status: string;
  priority: string;
  severity: string;
  created_at: string;
  platform: string;
  views: number;
  title: string;
  author: string;
}

export interface TimelineItem {
  timestamp: number;
  label: string;
  text: string;
  flagged: boolean;
  image?: string;   // data-URI миниатюра реального кадра (для собранного/загруженного видео)
  ocr?: string;
  objects?: string[];
}

export interface OcrItem {
  text: string;
  confidence: number;
  frame: number;
}

export interface DetectedObject {
  label: string;
  confidence: number;
}

export interface RiskFactor {
  channel: string;
  weight: string;
  detail: string;
}

export interface EntityRef {
  id: string;
  type: string;
  value: string;
  risk: number;
  timestamp_seconds?: number;
}

export interface RelatedCase {
  case_id: string;
  title: string;
  category: string;
  risk_score: number;
  similarity: number;
  reason: string;
}

export interface CaseDetail {
  id: string;
  video_id: string;
  risk_score: number;
  confidence: number;
  category: string;
  status: string;
  priority: string;
  severity: string;
  summary: string;
  verdict: string;
  risk_speech: number;
  risk_audio: number;
  risk_ocr: number;
  risk_visual: number;
  risk_metadata: number;
  risk_network: number;
  timeline: TimelineItem[];
  ocr_evidence: OcrItem[];
  detected_objects: DetectedObject[];
  risk_factors: RiskFactor[];
  recommendations: string[];
  subtitles: { timestamp: number; label: string; text: string }[];
  audio_markers: { label: string; detail: string; confidence: number }[];
  indicators: { id: string; name: string; category: string; channel: string; severity: string; matched_phrases: string[] }[];
  assignee: string;
  analyst_verdict: string;
  review_notes: string;
  reviewed_at: string | null;
  city: string;
  country: string;
  latitude: number;
  longitude: number;
  created_at: string;
  updated_at: string;
  transcript: string;
  campaign_id: string | null;
  campaign_name: string | null;
  video: {
    id: string;
    title: string;
    platform: string;
    url: string;
    source_id: string | null;
    views: number;
    likes: number;
    shares: number;
    duration_seconds: number;
    publish_date: string;
    thumbnail_color: string;
    analysis_status: string;
  } | null;
  account: {
    id: string;
    username: string;
    display_name: string;
    platform: string;
    followers: number;
    avg_risk: number;
    verified: boolean;
    country: string;
    city: string;
  } | null;
  entities: EntityRef[];
  related_cases: RelatedCase[];
}

export interface Campaign {
  id: string;
  name: string;
  category: string;
  risk: number;
  estimated_reach: number;
  status: string;
  first_seen: string;
  last_seen: string;
  explanation?: string;
  video_count: number;
  account_count: number;
  entity_count: number;
}

export interface AccountBrief {
  id: string;
  username: string;
  display_name: string;
  platform: string;
  followers: number;
  avg_risk: number;
  verified: boolean;
  country: string;
  city: string;
  video_count?: number;
}

export interface EntityListItem {
  id: string;
  type: string;
  value: string;
  risk: number;
  first_seen: string;
  last_seen: string;
  linked_cases: number;
}

export interface GraphNode {
  id: string;
  type: string;
  label: string;
  risk: number;
  meta: Record<string, unknown>;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  label: string;
}

export interface Source {
  id: string;
  platform: string;
  name: string;
  handle: string;
  status: string;
  collected: number;
  flagged: number;
  last_run: string;
  created_at: string;
}

export interface ActivityItem {
  id: number;
  kind: string;
  actor: string;
  case_id: string | null;
  message: string;
  meta: Record<string, unknown>;
  created_at: string;
}

export interface QueueItem {
  id: string;
  risk_score: number;
  confidence: number;
  category: string;
  severity: string;
  priority: string;
  status: string;
  analyst_verdict: string;
  assignee: string;
  title: string;
  platform: string;
  views: number;
  author: string;
  created_at: string;
  indicators: string[];
}

  export interface Pattern {
    id: string;
    name: string;
    category: string;
    channel: string;
    severity: string;
    description: string;
    phrases: string[];
    custom?: boolean;
    matches: number;
    coverage_pct: number;
  }

export interface WatchlistItem {
  id: string;
  term: string;
  type: string;
  severity: string;
  note: string;
  hits: number;
  enabled: boolean;
  created_at: string;
}

export interface AlertItem {
  id: number;
  case_id: string | null;
  watchlist_id: string | null;
  title: string;
  detail: string;
  severity: string;
  is_read: boolean;
  created_at: string;
}

export interface CommentItem {
  id: number;
  author: string;
  body: string;
  created_at: string;
}
