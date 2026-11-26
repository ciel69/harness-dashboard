// Public API of `features/lang-switch` - the interface language control.
//
// One component, exported here and nowhere deeper (FSD R2.4): the shell
// mounts it once in the top bar, and the language itself lives where every
// reader already imports it from - `shared/i18n`, whose registry owns the
// persistence and the reactivity.

export { default as LangSwitch } from "./LangSwitch.vue";
