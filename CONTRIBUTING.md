# Contributing

Thanks for your interest in okx-perp-watch.

- **Bug reports**: open an issue with the config you used (remove any webhook
  URL), the command you ran, and the output you got.
- **Feature requests**: open an issue describing the alert you wish existed.
  Webhook presets for chat tools and mark-price support are already on the
  roadmap.
- **Pull requests**: keep the zero-dependency rule (Python standard library
  only), add or update tests in `tests/`, and make sure
  `python3 -m unittest discover -s tests -v` passes.

This tool is read-only by design: changes that add account access, API keys,
or order placement will not be merged.
