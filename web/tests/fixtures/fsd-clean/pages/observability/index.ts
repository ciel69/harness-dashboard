// Fixture: a clean FSD tree; the checker must exit 0 on it. It covers a layer
// importing one below it, a slice's own deep internals, a shared segment entry,
// echarts inside its home, network inside its home, and import.meta.glob.

import { costQuery } from "@/entities/otel";
import { formatMoney } from "@/shared/lib";
import { BaseChart } from "@/shared/ui/chart";

export const clean = { costQuery, formatMoney, BaseChart };
