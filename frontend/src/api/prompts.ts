/**
 * Prompt Registry API integration.
 */

import { request } from './client';
import {
  PromptFamilyCreate,
  PromptFamilyResponse,
  PromptVersionCreate,
  PromptVersionResponse,
  RenderRequest,
  RenderResponse,
} from '../types/prompt';

export const PromptsApi = {
  listFamilies: (params?: { tag?: string; search?: string; limit?: number; offset?: number }) =>
    request<PromptFamilyResponse[]>('/prompts', { method: 'GET', params }),

  getFamily: (familyId: string) =>
    request<PromptFamilyResponse>(`/prompts/${encodeURIComponent(familyId)}`, { method: 'GET' }),

  createFamily: (payload: PromptFamilyCreate) =>
    request<PromptFamilyResponse>('/prompts', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listVersions: (familyId: string, status?: string) =>
    request<PromptVersionResponse[]>(`/prompts/${encodeURIComponent(familyId)}/versions`, {
      method: 'GET',
      params: { status },
    }),

  getVersion: (familyId: string, version: string) =>
    request<PromptVersionResponse>(
      `/prompts/${encodeURIComponent(familyId)}/versions/${encodeURIComponent(version)}`,
      { method: 'GET' }
    ),

  createVersion: (familyId: string, payload: PromptVersionCreate) =>
    request<PromptVersionResponse>(`/prompts/${encodeURIComponent(familyId)}/versions`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  publishVersion: (familyId: string, version: string) =>
    request<PromptVersionResponse>(
      `/prompts/${encodeURIComponent(familyId)}/versions/${encodeURIComponent(version)}/publish`,
      { method: 'POST' }
    ),

  deprecateVersion: (familyId: string, version: string) =>
    request<PromptVersionResponse>(
      `/prompts/${encodeURIComponent(familyId)}/versions/${encodeURIComponent(version)}/deprecate`,
      { method: 'POST' }
    ),

  renderVersion: (familyId: string, version: string, payload: RenderRequest) =>
    request<RenderResponse>(
      `/prompts/${encodeURIComponent(familyId)}/versions/${encodeURIComponent(version)}/render`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),
};

