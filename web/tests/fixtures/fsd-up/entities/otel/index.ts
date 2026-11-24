// Fixture (negative: LAYER-UP). An `entities` file importing `widgets` - a
// layer above it. The only finding in this tree must be the LAYER-UP line.
import { CostWidget } from "@/widgets/otel-cost";

export const relay = CostWidget;
