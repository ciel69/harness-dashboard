// Fixture (clean): app is the top layer, so importing anything is legal.
// import.meta.glob takes a glob pattern, not a module specifier.

import { costQuery } from "@/entities/otel";
import { BaseChart } from "@/shared/ui/chart";

const pages = import.meta.glob("../../pages/*/index.ts", { eager: true });

export const app = { costQuery, BaseChart, pages };
