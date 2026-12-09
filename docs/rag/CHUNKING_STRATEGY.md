# Chunking Strategy

Use document structure before fixed token windows. Preserve headings, paragraph boundaries and table context. Do not separate table values from column headers. Use configurable maximum token/character budget and overlap. Store page spans and offsets. Evaluate chunk sizes against retrieval recall, citation precision and context redundancy. Version the chunker so reprocessing is reproducible.
