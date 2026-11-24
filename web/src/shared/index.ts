// Public entry of the `shared` layer.
//
// Layers above `shared` reach its segments through their own `index.ts`
// (`shared/lib`, `shared/api`, `shared/ui/chart`); this file is the layer's own
// entry, kept so the layer exists as a package. It is exported empty on purpose:
// a barrel that re-exports every segment would hide which segment a caller
// actually depends on, and `scripts/check-fsd.mjs` works on segments.

export {};
