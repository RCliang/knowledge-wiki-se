import { useMemo, useState } from 'react';
import { Card } from '@astryxdesign/core/Card';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { Text } from '@astryxdesign/core/Text';
import { Badge } from '@astryxdesign/core/Badge';
import { Button } from '@astryxdesign/core/Button';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Icon } from '@astryxdesign/core/Icon';
import {
  MagnifyingGlassPlusIcon,
  MagnifyingGlassMinusIcon,
  ArrowsPointingOutIcon,
  ArrowPathIcon,
} from '@heroicons/react/24/outline';
import type { WikiGraph } from '../api';

export function MiniGraph({
  graph,
  centerId,
  onSelectNode,
  onExpandFull,
  height = 260,
  maxNodes = 24,
  title = '关系图谱',
}: {
  graph: WikiGraph | null;
  centerId?: string;
  onSelectNode: (path: string) => void;
  onExpandFull?: () => void;
  height?: number;
  maxNodes?: number;
  title?: string;
}) {
  const [zoom, setZoom] = useState(1);
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const layout = useMemo(() => {
    if (!graph || graph.nodes.length === 0) return null;
    const width = 640;
    const cx = width / 2;
    const cy = height / 2;
    const nodes = graph.nodes.slice(0, maxNodes);
    const nodeIds = new Set(nodes.map((n) => n.id));
    const edges = graph.edges.filter((e) => nodeIds.has(e.source) && nodeIds.has(e.target));

    const positions = new Map<string, { x: number; y: number }>();
    const centerNode = nodes.find((n) => n.id === centerId) || nodes[0];
    const others = nodes.filter((n) => n.id !== centerNode.id);
    positions.set(centerNode.id, { x: cx, y: cy });

    // Two concentric rings when > 10 neighbors to avoid label overlap
    const innerCount = Math.min(others.length, 10);
    const outerCount = Math.max(0, others.length - innerCount);
    const r1x = Math.min(width * 0.27, 165);
    const r1y = Math.min(height * 0.28, 95);
    const r2x = Math.min(width * 0.43, 270);
    const r2y = Math.min(height * 0.42, 160);

    others.forEach((node, idx) => {
      if (idx < innerCount) {
        const angle = (2 * Math.PI * idx) / Math.max(innerCount, 1) - Math.PI / 2;
        positions.set(node.id, { x: cx + Math.cos(angle) * r1x, y: cy + Math.sin(angle) * r1y });
      } else {
        const j = idx - innerCount;
        const angle = (2 * Math.PI * j) / Math.max(outerCount, 1) - Math.PI / 2 + Math.PI / Math.max(outerCount, 1);
        positions.set(node.id, { x: cx + Math.cos(angle) * r2x, y: cy + Math.sin(angle) * r2y });
      }
    });

    return { width, cx, cy, nodes, edges, positions, centerNode };
  }, [graph, centerId, height, maxNodes]);

  if (!layout) {
    return (
      <Card variant="muted" padding={3}>
        <EmptyState title="暂无图谱节点" description="当前页面没有关联的双向链接。" isCompact />
      </Card>
    );
  }

  const neighborIds = new Set<string>();
  if (hoveredId) {
    neighborIds.add(hoveredId);
    for (const e of layout.edges) {
      if (e.source === hoveredId) neighborIds.add(e.target);
      if (e.target === hoveredId) neighborIds.add(e.source);
    }
  }

  const vbW = layout.width / zoom;
  const vbH = height / zoom;
  const vbX = layout.cx - vbW / 2;
  const vbY = layout.cy - vbH / 2;

  return (
    <Card variant="default" padding={2}>
      <VStack gap={2}>
        <HStack hAlign="between" vAlign="center" paddingInline={1} wrap="wrap" gap={1}>
          <HStack gap={1.5} vAlign="center">
            <Text type="label" weight="semibold" size="sm">
              {title}
            </Text>
            <Badge label={`${layout.nodes.length} 节点`} variant="yellow" />
            <Badge label={`${layout.edges.length} 边`} variant="blue" />
          </HStack>
          <HStack gap={0.5} vAlign="center">
            <Button
              label="放大"
              isIconOnly
              variant="ghost"
              size="sm"
              icon={<Icon icon={MagnifyingGlassPlusIcon} size="sm" />}
              onClick={() => setZoom((z) => Math.min(2.4, +(z + 0.25).toFixed(2)))}
            />
            <Button
              label="缩小"
              isIconOnly
              variant="ghost"
              size="sm"
              icon={<Icon icon={MagnifyingGlassMinusIcon} size="sm" />}
              onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.25).toFixed(2)))}
            />
            <Button
              label="重置缩放"
              isIconOnly
              variant="ghost"
              size="sm"
              icon={<Icon icon={ArrowPathIcon} size="sm" />}
              onClick={() => setZoom(1)}
            />
            {onExpandFull && (
              <Button
                label="全屏图谱"
                variant="secondary"
                size="sm"
                icon={<Icon icon={ArrowsPointingOutIcon} size="sm" />}
                onClick={onExpandFull}
              />
            )}
          </HStack>
        </HStack>
        <svg
          viewBox={`${vbX} ${vbY} ${vbW} ${vbH}`}
          width="100%"
          height={height}
          role="img"
          aria-label="Wiki 节点关系图谱">
          {layout.edges.map((edge, idx) => {
            const p1 = layout.positions.get(edge.source);
            const p2 = layout.positions.get(edge.target);
            if (!p1 || !p2) return null;
            const highlighted = hoveredId && (edge.source === hoveredId || edge.target === hoveredId);
            const dimmed = hoveredId && !highlighted;
            return (
              <line
                key={idx}
                x1={p1.x}
                y1={p1.y}
                x2={p2.x}
                y2={p2.y}
                stroke={highlighted ? 'var(--color-background-accent)' : 'var(--color-border-primary)'}
                strokeWidth={highlighted ? 2.2 : 1.2}
                strokeOpacity={dimmed ? 0.2 : 0.75}
              />
            );
          })}
          {layout.nodes.map((node) => {
            const pos = layout.positions.get(node.id);
            if (!pos) return null;
            const isCenter = node.id === layout.centerNode.id;
            const isHovered = node.id === hoveredId;
            const dimmed = hoveredId && !neighborIds.has(node.id);
            const shortLabel = node.slug.length > 18 ? `${node.slug.slice(0, 16)}…` : node.slug;
            return (
              <g
                key={node.id}
                onClick={() => onSelectNode(node.id)}
                onMouseEnter={() => setHoveredId(node.id)}
                onMouseLeave={() => setHoveredId(null)}
                style={{ cursor: 'pointer', opacity: dimmed ? 0.3 : 1 }}>
                <circle
                  cx={pos.x}
                  cy={pos.y}
                  r={isCenter ? 13 : isHovered ? 11 : 8}
                  fill={isCenter || isHovered ? 'var(--color-background-accent)' : 'var(--color-background-yellow)'}
                  stroke="var(--color-border-primary)"
                  strokeWidth={isCenter || isHovered ? 2 : 1.4}
                />
                <text
                  x={pos.x}
                  y={pos.y + (isCenter ? 26 : 20)}
                  textAnchor="middle"
                  fontSize={isCenter || isHovered ? '11.5' : '10'}
                  fontWeight={isCenter || isHovered ? '600' : '400'}
                  fill="var(--color-text-primary)">
                  {shortLabel}
                </text>
              </g>
            );
          })}
        </svg>
      </VStack>
    </Card>
  );
}
