# TODO

## Claude-API translation queue (budget ~$40 total; key in `.env`)

Tool: `python api_translate.py <src> --lang ... --cache cache/api/<book>.json --all --no-review --cap N`
(Opus 5.5 translates, per-stanza cache on disk, hard spend cap; Sonnet review only on a ~10% sample).
Measured: about $0.0066 per eight-line stanza for Opus alone.

- [x] Araucana I — sample approved; full run in progress (cap $8). Then build into
      `config/araucana.yaml` as a pre-translated file and review before replacing the book.
- [ ] **Araucana II–III (cantos 16–37), `input/araucana2_es.txt`** — deliberately deferred
      (~$9.50 Opus-only). Run after the other works if budget remains.
- [ ] Franciade, Theuerdank (both typefaces), Urania, Meleagris, Africa, Greek Epigrams;
      Rhodoman Greek/Latin.
- [ ] Hugo's Légende / Salmasius / Sidonius poems / Biblical-epics remainder need sources
      and configs first.

## Other open items
- Update `TEXT_STATUS` in `make_catalogue.py` (Henriade and Der letzte Ritter now have human
  PD translations) and regenerate CATALOGUE.md.
- Rebuild the Ritter + Murtenlied combined volume (wording fixed after its last build).
- Der Messias GPU correction pass (Golgatha→Golgotha bug in fetch_egestorff.py), rebuild.
