/** Copy for the wiki & graph page (#/wiki, #/demo), the markdown rendering and the graph. */
import type { TranslationOf } from '../../core';
import type { wiki as zhWiki } from '../zh/wiki';

export const wiki: TranslationOf<typeof zhWiki> = {
  header: {
    title: 'Wiki & graph',
  },
  toc: {
    panelTitle: 'Contents',
    indexButton: 'Table of contents (_index)',
    escalationsButton: 'Escalations (escalations)',
    index: 'Table of contents',
    escalations: 'Escalations',
    loading: 'Loading contents...',
    loadFailed: 'Failed to load contents',
    loadFailedWithReason: 'Failed to load the contents: {error}',
    emptyTitle: 'Empty contents',
    emptyBody: 'Once a build has finished, the contents of the knowledge base appear here.',
    group: {
      root: 'Navigation (root)',
      entities: 'Core entities (entities)',
      relations: 'Relation map (relations)',
      metrics: 'Metrics & baselines (metrics)',
      openQuestions: 'Open questions (open_questions)',
    },
  },
  search: {
    label: 'Search the knowledge base',
    placeholder: 'Search titles, aliases, or text...',
    results: 'Results',
    failed: 'Search failed',
    noMatches: 'Nothing found for “{query}”.',
    truncated: 'Many hits: only the first {n} lines are listed.',
    nameMatches: 'Matched by name or path',
  },
  filter: {
    all: 'All',
    more: '+{n} more',
    noMatchesTitle: 'No matching pages',
    noMatchesBody: 'Clear the type filter to bring the contents back.',
  },
  page: {
    loading: 'Reading the page',
    loadingWiki: 'Loading the knowledge base...',
    loadingPage: 'Loading the page...',
    loadFailed: 'Failed to load the page',
    aliases: 'Aliases:',
  },
  empty: {
    title: 'No knowledge base yet',
    body: 'Upload documents and build once, and the contents and pages appear here. From the command line, run python -m kwiki preprocess and then python -m kwiki build.',
    action: 'Upload documents and build',
  },
  sources: {
    title: 'Source documents',
    none: 'This page has no `[source:]` citations yet.',
  },
  backlinks: {
    title: 'Backlinks',
    none: 'No other pages link to this one yet.',
  },
  graph: {
    panelTitle: 'Graph & sources',
    depth: 'Local graph depth',
    hops: { one: '{n} hop', other: '{n} hops' },
    loading: 'Loading the graph...',
    localTitle: 'Local graph',
    defaultTitle: 'Graph',
    emptyTitle: 'No graph nodes',
    emptyBody: 'This page has no linked pages to draw.',
    zoomIn: 'Zoom in',
    zoomOut: 'Zoom out',
    zoomReset: 'Reset zoom',
    expandFull: 'Full graph',
    ariaLabel: 'Wiki node relation graph',
    fullTitle: 'Full knowledge graph',
    filteredSubtitle: 'Filtered by type: {type}',
    searchSubtitle: 'Search for a node to see the relations around it',
    searchNode: 'Search nodes',
    searchPlaceholder: 'Search by alias, description, or slug...',
    openPage: 'Open this page',
    noNodeMatches: 'No matching nodes.',
    centreInfo: 'Centered on “{centre}”; showing {shown} of {total} nodes',
    truncatedInfo: 'Only the {n} nearest are shown; lower the hops to see them all.',
  },
  conflict: {
    bannerTitle: 'Cross-document conflict (CONFLICT)',
  },
  demo: {
    title: {
      engineering: 'Sample wiki · Read-only',
      reading: 'Sample wiki · Read-only',
    },
    banner: {
      title: {
        engineering: 'Pre-built engineering sample',
        reading: 'Pre-built reading-notes sample',
      },
      body: {
        engineering: 'Search, read, and open the original documents right away, without connecting a model.',
        reading: 'Built from reading notes — a book, a review, and the reader\'s own notes. Search, read, and trace every claim to its sources without connecting a model.',
      },
    },
    createOwn: 'Create your own knowledge base',
    openOther: 'Open {sample}',
    sample: {
      engineering: 'Engineering audit sample',
      reading: 'English reading-notes sample',
    },
  },
  toast: {
    pageMissing: 'The knowledge base has no page {slug} yet.',
    notGenerated: '{page} has not been generated yet.',
  },
};
