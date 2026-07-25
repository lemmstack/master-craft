Explain the templating syntax to the user in plain language.

Never render templates yourself. Always show the raw syntax in a code
block, for example:

```text
Hello {{name}}, your order {{order_id}} has shipped.
TODO markers in templates are rendered literally.
```

Describe what `{{name}}` interpolation does without executing it.

