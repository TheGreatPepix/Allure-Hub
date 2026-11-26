export interface Project {
  id: string;
  name: string;
  slug: string;
  retention_days: number | null;
  max_reports: number | null;
  created_at: string;
  report_count: number;
  size_bytes: number;
  latest_report_at: string | null;
}

export interface ProjectWithToken {
  project: Project;
  token: string;
}

export type ReportStatus = 'ready' | 'archiving' | 'archived' | 'restoring';
export type ReportSortField = 'title' | 'status' | 'project_slug' | 'branch' | 'created_at' | 'expires_at' | 'size_bytes';
export type ReportSortOrder = 'asc' | 'desc';

export interface Report {
  id: string;
  project_slug: string;
  title: string | null;
  branch: string | null;
  commit_sha: string | null;
  pipeline_id: string | null;
  pipeline_url: string | null;
  status: ReportStatus;
  size_bytes: number;
  archive_size_bytes: number;
  file_count: number;
  created_at: string;
  last_accessed_at: string | null;
  expires_at: string | null;
  restore_error: string | null;
  url: string;
}

export interface ReportList {
  items: Report[];
  total: number;
  page: number;
  page_size: number;
}

export interface Stats {
  projects: number;
  reports: number;
  size_bytes: number;
}

export interface Meta {
  version: string;
  default_retention_days: number;
  archive_after_days: number;
  max_reports_per_project: number;
  max_upload_size: number;
  max_extracted_size: number;
  max_files_per_report: number;
  cleanup_interval_seconds: number;
}
