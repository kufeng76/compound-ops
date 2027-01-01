import { fileURLToPath } from "node:url";
import * as SkillFilesystem from "@deepseek-ai/dsh-skill-filesystem";

export const name = "compound-ops-skills";
export const inject = ["skills"];

export function apply(ctx) {
  ctx.plugin(SkillFilesystem, {
    providerName: "compound-ops",
    includeDefaultRoots: false,
    customSkillDirs: [fileURLToPath(new URL("../skills", import.meta.url))],
  });
}
