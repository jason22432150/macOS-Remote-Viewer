# In-app MCP guide

The already-approved Settings guide is documentation only. In Settings → Diagnostics, show a collapsed disclosure, with a Codex / Cursor / Claude picker once expanded. Reuse the current preferences and permission wording; do not alter them. Each card has destination, exact snippet, explicit Copy button and localizable feedback. Installation launchers target the running App executable when it is available and use the documented /Applications path as fallback. No writes to AI clients, no auto-configuration or launches.

1. Write tests for the four snippet formats, fallback and quoted paths, per-client steps and both languages. Add Foundation-only MCPSetupGuide plus localization.
2. Add MCPSetupGuideView to the Settings form. Only button presses can write the displayed string to the system pasteboard. Show short activation, restart, and tools checks plus links to existing and official docs.
3. Extend the opt-in integration probe to render the embedded, expanded guide on synthetic Settings with its own UUID pasteboard; verify localized content, copying and packaged launcher reference. Save a synthetic screenshot to CI artifact if the renderer can produce one. Run Swift tests and package entrypoint smoke. Update Draft PR #3 only.
