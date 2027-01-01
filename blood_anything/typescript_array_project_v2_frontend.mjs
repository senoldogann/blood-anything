/** Fixed opt-in V2 syntax observer. The shared frontend owns framing and pin checks. */
import { pathToFileURL } from "node:url";
import { observeArrayProjectV2 } from "./typescript_array_project_frontend.mjs";

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) observeArrayProjectV2();
