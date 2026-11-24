// Fixture (clean): a public API of a slice, reached from a page. The page
// imports `@/entities/otel` (the slice), never `@/entities/otel/model/queries`.
export { costQuery } from "./model/queries";
