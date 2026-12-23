import type { ReactNode } from 'react';
import { Drawer, DrawerHeader } from '@astryxdesign/core/Drawer';
import { Layout, LayoutContent, LayoutPanel } from '@astryxdesign/core/Layout';

/** Keep the article or diff at full width when there isn't room for a docked panel. */
export function AdaptivePanel({ compact, open, onClose, label, width, side = 'start', children }: {
  compact: boolean;
  open: boolean;
  onClose: () => void;
  label: string;
  width: number;
  side?: 'start' | 'end';
  children: ReactNode;
}) {
  if (!compact) {
    return <LayoutPanel width={width} hasDivider padding={3} label={label}>{children}</LayoutPanel>;
  }
  const onOpenChange = (next: boolean) => { if (!next) onClose(); };
  return (
    <Drawer isOpen={open} label={label} side={side} onOpenChange={onOpenChange}>
      <Layout
        height="fill"
        header={<DrawerHeader title={label} hasDivider onOpenChange={onOpenChange} />}
        content={<LayoutContent padding={3}>{children}</LayoutContent>}
      />
    </Drawer>
  );
}
