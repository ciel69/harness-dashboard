// Fixture (negative: CROSS-SLICE). A page importing a *different page's* slice
// of the same layer. Same layer, different slice - R2.3 forbids it.
import { ObservabilityPage } from "@/pages/observability";

export const alsoAThing = ObservabilityPage;
