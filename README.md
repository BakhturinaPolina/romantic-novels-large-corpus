# Themes and Reader Ratings in Romance Novels

This project examines how the themes of English-language romance novels relate to two Goodreads outcomes — the average score a book receives and the number of ratings it attracts. The first captures how readers who rated a book evaluated it. The second provides a measure of its visibility among Goodreads users. Neither directly measures readership.

The analysis connects sentence-level topic modeling with book-level statistical comparisons. Its central methodological question is how to turn clusters of similar sentences into defensible measures of literary concepts such as commitment, protectiveness and narrative resolution.

## Corpus and methods

The language screen retained 16,000 novels. The statistical analysis covers 15,999 books by 8,263 authors.

1. **Topic modeling.** The pipeline extracts sentences from EPUB files and encodes them with pretrained sentence transformers. BERTopic models are fitted on a stratified sample of about 500,000 sentences. Bayesian optimization compares topic coherence and diversity across 480 trials, 160 for each of three embedding models.
2. **Thematic measurement.** The selected model assigns topics to sentences. A thematic taxonomy groups related topics into book-level measures. Contextual checks assess whether the passages behind each measure express the intended literary concept. For hypotheses about narrative development, the analysis also tracks where passages occur within each book.
3. **Statistical analysis.** Six prespecified hypotheses compare high- and low-rated books using effect sizes and bootstrap intervals. The analysis accounts for books by the same author. A separate set of regression models examines how themes relate to adjusted ratings and rating counts.

## Research status

After the thematic measures were refined, none of the six hypotheses met all confirmation criteria. Some proposed concepts could no longer be measured reliably enough to test. The [scientific documentation](SCIENTIFIC_README.md) gives the measurement decisions and outcomes for each hypothesis. The [research report](docs/index.html) presents the model selection, group comparisons and exploratory regressions.

## Reproducibility

The public checkout includes the analysis code, notebooks, configuration files and aggregate results. The [evidence registry](results/portfolio/evidence_registry.csv) links reported estimates to their source analyses.

### Full modeling environment

Training requires Python 3.12+, CUDA 12.x, a compatible GPU and local corpus files. The original novels, sentence data, model weights and raw optimization logs are excluded from the public checkout. Rebuilding the aggregate trial table requires those logs.

```bash
git clone https://github.com/BakhturinaPolina/romantic-novels-large-corpus.git
cd romantic-novels-large-corpus
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-venv.txt
pip install --no-deps octis==1.14.0
python -m spacy download en_core_web_sm
cp .env.example .env   # add secrets only if you use LLM labeling stages
python -m src.common.check_gpu_setup
```

The [Makefile](Makefile) defines the pipeline stages. Only the LLM labeling steps require an API key.

## License and credit

[MIT](LICENSE) · Polina Bakhturina · 2026

Built with [BERTopic](https://github.com/MaartenGr/BERTopic), [OCTIS](https://github.com/MIND-Lab/OCTIS), [RAPIDS cuML](https://github.com/rapidsai/cuml), and [SentenceTransformers](https://www.sbert.net/).

```bibtex
@software{romantic_novels_nlp,
  title  = {What Gets Read Is Not What Gets Loved:
            Romantic Novels NLP Research Pipeline},
  author = {Bakhturina, Polina},
  year   = {2026},
  url    = {https://github.com/BakhturinaPolina/romantic-novels-large-corpus}
}
```
