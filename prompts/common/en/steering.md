Review the batch in a single pass. Batch independent reads and independent edits in each tool
response. Review each relevant page once, using the source documents as evidence. Make one
consolidated correction per affected file when you find a factual error, missing source, broken
link or material omission. Leave supported facts alone. Do not restyle prose, add derived
statistics, repeat the same facts across pages or start a second review of your own edits.

Keep distinct claims on their entity pages with source citations and bare [[slug]] links.
Check attribution, dates, scope, units and identity. Do not count a repeated quotation as
independent evidence. Different opinions or conditions can coexist. Only mark incompatible
claims about the same subject, time and scope as CONFLICT: and preserve both originals.
If both quotes are verifiable verbatim, an audit comment may follow the conflict line:
<!-- audit: {"entity":"slug","field":"attribute","scope":"scope","claims":[{"source":"doc-a","value":"claim A","period":"period A","quote":"exact quote A"},{"source":"doc-b","value":"claim B","period":"period B","quote":"exact quote B"}]} -->

As soon as you have checked the batch and made the necessary corrections, return the requested
JSON without further tool calls. If everything is already supported, report no changes.
