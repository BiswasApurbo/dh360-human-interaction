export interface QAPair {
  question: string;
  answer: string;
}

export type PersonStatus = "active" | "suspended";
export type ConsentStatus = "granted" | "withdrawn" | "pending" | "refused";

export interface ConsentAuditRecord {
  audit_id: string;
  person_id: string;
  tenant_id: string | null;
  previous_status: string;
  new_status: string;
  changed_by_uid: string;
  changed_by_name: string | null;
  notes: string | null;
  timestamp: string;
}

export interface PersonProfile {
  person_id: string;
  display_name: string;
  preferred_name: string | null;
  tenant_id?: string | null;
  robot_id?: string | null;
  status: PersonStatus | string;
  consent_status: ConsentStatus | string;
  consent_timestamp: string | null;
  created_at: string;
  updated_at: string;
}

export interface PersonContext {
  person_id: string;
  display_name: string;
  preferred_name: string | null;
  role: string | null;
  department: string | null;
  office_room: string | null;
  working_hours: string | null;
  profile_description: string | null;
  qa_pairs: QAPair[];
}

/** A profile with every editable field. */
export type PersonDetails = PersonProfile & PersonContext;

export interface CreatePersonInput {
  /** Single-step registration: the person is saved only once face capture succeeds. */
  face_registration?: boolean;
  consent_confirmed?: boolean;
  display_name: string;
  preferred_name?: string | null;
  tenant_id?: string | null;
  robot_id?: string | null;
  role?: string | null;
  department?: string | null;
  office_room?: string | null;
  working_hours?: string | null;
  profile_description?: string | null;
  qa_pairs?: QAPair[];
}

export interface UpdatePersonInput {
  display_name?: string;
  preferred_name?: string | null;
  tenant_id?: string | null;
  robot_id?: string | null;
  status?: PersonStatus;
  consent_status?: ConsentStatus;
  role?: string | null;
  department?: string | null;
  office_room?: string | null;
  working_hours?: string | null;
  profile_description?: string | null;
  qa_pairs?: QAPair[];
}
