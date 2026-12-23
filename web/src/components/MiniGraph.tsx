import { useEffect, useMemo, useRef, useState } from 'react';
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
import { ellipseWay, fitLabel } from '../graph';
import { useI18n } from '../i18n';

const PER_RING = 12; // one ring per this many nodes, so that there is room for their labels
const MIN_ROOM = 100; // pixels of label however crowded a ring is: less would not name a page
const MAX_ROOM = 240;

export function MiniGraph({
  graph,
  centerId,
  onSelectNode,
  onExpandFull,
  height = 260,
  maxNodes = 24,
  title,
}: {
  graph: WikiGraph | null;
  centerId?: string;
  onSelectNode: (path: string) => void;
  onExpandFull?: () => void;
  height?: number;
  maxNodes?: number;
  /** The graph's name in the heading; left out, the default one is shown. */
  title?: string;
}) {
  const { t } = useI18n();
  const heading = title ?? t('wiki.graph.defaultTitle');
  const [zoom, setZoom] = useState(1);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const drawing = useRef<HTMLDivElement | null>(null);
  // The width the drawing is laid out in, measured rather than assumed: one unit of it is one pixel,
  // so labels come out at the size they were given.
  const [available, setAvailable] = useState(0);
  useEffect(() => {
    const element = drawing.current;
    if (!element) return;
    const measure = () => setAvailable(element.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const layout = useMemo(() => {
    if (!graph || graph.nodes.length === 0) return null;
    const width = available || 640;
    const cx = width / 2;
    const cy = height / 2;
    const nodes = graph.nodes.slice(0, maxNodes);
    const nodeIds = new Set(nodes.map((n) => n.id));
    const edges = graph.edges.filter((e) => nodeIds.has(e.source) && nodeIds.has(e.target));

    // Each node's place, and the width its label has to itself there.
    const positions = new Map<string, { x: number; y: number; room: number }>();
    const centerNode = nodes.find((n) => n.id === centerId) || nodes[0];
    const others = nodes.filter((n) => n.id !== centerNode.id);
    positions.set(centerNode.id, { x: cx, y: cy, room: Math.min(MAX_ROOM, width - 24) });

    // Rings around the center, the nearest nodes on the innermost. A ring holds as many nodes as its
    // size gives room for the labels of, so the outer ones take more than the inner; each is turned a
    // little against the one before it, so no node hides behind another.
    const rings = Math.max(1, Math.ceil(others.length / PER_RING));
    const reachX = Math.max(40, Math.min(width * 0.45, width / 2 - 50)); // labels reach about 50 either side
    const reachY = Math.max(30, Math.min(height * 0.43, height / 2 - 30));
    let left = others.length;
    for (let ring = 0; ring < rings; ring++) {
      // Of the nodes left, this ring's share: its radius against the sum of the radii still to fill.
      const further = (rings * (rings + 1) - ring * (ring + 1)) / 2;
      const onRing = ring === rings - 1 ? left : Math.round((left * (ring + 1)) / further);
      left -= onRing;
      // What a label has to itself on this ring: its share of the way around it.
      const reach = (ring + 1) / rings;
      const room = Math.max(MIN_ROOM, Math.min(MAX_ROOM, ellipseWay(reachX * reach, reachY * reach) / onRing));
      others.slice(others.length - left - onRing, others.length - left).forEach((node, index) => {
        const angle = (2 * Math.PI * index) / onRing - Math.PI / 2 + (ring * Math.PI) / onRing;
        positions.set(node.id, {
          x: cx + Math.cos(angle) * reachX * reach,
          y: cy + Math.sin(angle) * reachY * reach,
          room,
        });
      });
    }

    return { width, cx, cy, nodes, edges, positions, centerNode };
  }, [graph, centerId, height, maxNodes, available]);

  if (!layout) {
    return (
      <Card variant="muted" padding={3}>
        <EmptyState title={t('wiki.graph.emptyTitle')} description={t('wiki.graph.emptyBody')} isCompact />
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

  // The centre is drawn over the others, and what is hovered over everything: they are what is being looked at.
  const over = (node: { id: string }) =>
    Number(node.id === layout.centerNode.id) + Number(node.id === hoveredId);
  const drawn = layout.nodes.slice().sort((a, b) => over(a) - over(b));

  return (
    <Card variant="default" padding={2}>
      <VStack ref={drawing} gap={2}>
        <HStack hAlign="between" vAlign="center" paddingInline={1} wrap="wrap" gap={1}>
          <HStack gap={1.5} vAlign="center">
            <Text type="label" weight="semibold" size="sm">
              {heading}
            </Text>
            <Badge label={t('common.count.nodes', { n: layout.nodes.length })} variant="yellow" />
            <Badge label={t('common.count.edges', { n: layout.edges.length })} variant="blue" />
          </HStack>
          <HStack gap={0.5} vAlign="center">
            <Button
              label={t('wiki.graph.zoomIn')}
              isIconOnly
              variant="ghost"
              size="sm"
              icon={<Icon icon={MagnifyingGlassPlusIcon} size="sm" />}
              onClick={() => setZoom((z) => Math.min(2.4, +(z + 0.25).toFixed(2)))}
            />
            <Button
              label={t('wiki.graph.zoomOut')}
              isIconOnly
              variant="ghost"
              size="sm"
              icon={<Icon icon={MagnifyingGlassMinusIcon} size="sm" />}
              onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.25).toFixed(2)))}
            />
            <Button
              label={t('wiki.graph.zoomReset')}
              isIconOnly
              variant="ghost"
              size="sm"
              icon={<Icon icon={ArrowPathIcon} size="sm" />}
              onClick={() => setZoom(1)}
            />
            {onExpandFull && (
              <Button
                label={t('wiki.graph.expandFull')}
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
          aria-label={t('wiki.graph.ariaLabel')}>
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
                stroke={highlighted ? 'var(--color-accent)' : 'var(--color-border-control)'}
                strokeWidth={highlighted ? 2.2 : 1.2}
                strokeOpacity={dimmed ? 0.2 : 0.75}
              />
            );
          })}
          {drawn.map((node) => {
            const pos = layout.positions.get(node.id);
            if (!pos) return null;
            const isCenter = node.id === layout.centerNode.id;
            const isHovered = node.id === hoveredId;
            const dimmed = hoveredId && !neighborIds.has(node.id);
            const size = isCenter ? 11.5 : 10;
            return (
              <g
                key={node.id}
                onClick={() => onSelectNode(node.id)}
                onMouseEnter={() => setHoveredId(node.id)}
                onMouseLeave={() => setHoveredId(null)}
                style={{ cursor: 'pointer', opacity: dimmed ? 0.3 : 1 }}>
                {/* A name cut short is read in full by resting on it. */}
                <title>{node.slug}</title>
                <circle
                  cx={pos.x}
                  cy={pos.y}
                  r={isCenter ? 13 : isHovered ? 11 : 8}
                  fill={isCenter || isHovered ? 'var(--color-accent)' : 'var(--color-background-yellow)'}
                  stroke="var(--color-border-emphasized)"
                  strokeWidth={isCenter || isHovered ? 2 : 1.4}
                />
                <text
                  x={pos.x}
                  y={pos.y + (isCenter ? 26 : 20)}
                  textAnchor="middle"
                  fontSize={size}
                  fontWeight={isCenter || isHovered ? '600' : '400'}
                  fill="var(--color-text-primary)">
                  {fitLabel(node.slug, pos.room, size)}
                </text>
              </g>
            );
          })}
        </svg>
      </VStack>
    </Card>
  );
}
