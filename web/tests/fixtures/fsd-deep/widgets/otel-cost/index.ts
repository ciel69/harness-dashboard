// Fixture (negative: DEEP-IMPORT). A widget reaching into another layer's
// slice internals instead of its public API. `entities/otel/model/queries` is
// legal *inside* that slice, but this is a different slice entirely.
import { costQuery } from "@/entities/otel/model/queries";

export const deep = costQuery;
