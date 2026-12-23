import { Bot, CalendarDays, CirclePlay, CircleCheck, GitBranch, Globe2, Mail, Newspaper, Network, SlidersHorizontal, SquareTerminal, Text, Webhook, Wrench } from 'lucide-react';
import type { Kind } from './api';

export const kinds = {
  manual: { title: 'Manual trigger', icon: CirclePlay, tone: 'green' },
  schedule: { title: 'Scheduled trigger', icon: CalendarDays, tone: 'green' },
  webhook: { title: 'Webhook trigger', icon: Webhook, tone: 'green' },
  agent: { title: 'LLM agent', icon: Bot, tone: 'purple' },
  tool: { title: 'Tool invocation', icon: Wrench, tone: 'blue' },
  branch: { title: 'Conditional branch', icon: GitBranch, tone: 'amber' },
  transform: { title: 'Data transformation', icon: SlidersHorizontal, tone: 'blue' },
  approval: { title: 'Human approval', icon: CircleCheck, tone: 'amber' },
  output: { title: 'Output', icon: SquareTerminal, tone: 'gray' },
} satisfies Record<Kind, { title: string; icon: typeof Bot; tone: string }>;

export const templateMeta = [
  { icon: Mail, tone: 'purple', type: 'Email' },
  { icon: GitBranch, tone: 'blue', type: 'Developer tools' },
  { icon: Text, tone: 'amber', type: 'Research' },
  { icon: Globe2, tone: 'green', type: 'HTTP' },
  { icon: Newspaper, tone: 'purple', type: 'Briefings' },
];

export const defaults: Partial<Record<Kind, Record<string, unknown>>> = {
  agent: { prompt: 'Summarize the workflow input.' },
  tool: { tool: 'datetime', args: { timezone: 'UTC' } },
  branch: { path: '', equals: true },
  output: { path: '' },
  transform: { path: '' },
};

export { Network };
