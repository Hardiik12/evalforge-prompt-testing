/**
 * Prompt Family and Version TypeScript types matching backend Pydantic schemas.
 */

export type PromptStatus = 'DRAFT' | 'PUBLISHED' | 'DEPRECATED';

export type VariableType = 'string' | 'number' | 'boolean' | 'json';

export interface VariableDefinition {
  name: string;
  type: VariableType;
  required?: boolean;
  default_value?: any;
  description?: string;
}

export interface MessageTemplate {
  role: 'system' | 'user' | 'assistant';
  template: string;
}

export interface PromptFamilyResponse {
  id: string;
  name: string;
  slug: string;
  description?: string | null;
  tags?: string[];
  created_at: string;
  updated_at: string;
}

export interface PromptVersionResponse {
  id: string;
  prompt_family_id: string;
  version_number: string;
  status: PromptStatus;
  prompt_fingerprint: string;
  messages: MessageTemplate[];
  variable_definitions: VariableDefinition[];
  change_summary?: string | null;
  created_at: string;
  published_at?: string | null;
}

export interface PromptFamilyCreate {
  name: string;
  slug: string;
  description?: string;
  tags?: string[];
}

export interface PromptVersionCreate {
  version_number: string;
  messages: MessageTemplate[];
  variable_definitions?: VariableDefinition[];
  change_description?: string;
}

export interface RenderRequest {
  variables: Record<string, any>;
}

export interface RenderResponse {
  rendered_messages: { role: string; content: string }[];
  variable_validation: {
    is_valid: boolean;
    missing_variables?: string[];
    type_errors?: Record<string, string>;
  };
  estimated_tokens?: number;
}

