import { spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const browser = process.argv[2] ?? "chromium";
// "reports" (WP-009-03): synthetic report intake and the leased worker are enabled, and
// the suite uploads the approved fixtures through the browser.
const suite = process.argv[3] ?? "administration";
if (!["chromium", "firefox"].includes(browser) || !["administration", "reports"].includes(suite) ||
    (suite === "reports" && browser !== "chromium") || process.argv.length > 4) {
  throw new Error("Usage: npm run test:live -- [chromium|firefox] [reports]");
}
const reports = suite === "reports";

const root = fileURLToPath(new URL("../../../", import.meta.url));
const frontend = join(root, "frontend");
const temporaryRoot = await realpath(tmpdir());
const project = `aegis-ac05-${randomBytes(6).toString("hex")}`;

async function availablePort() {
  const listener = createServer();
  await new Promise((resolve, reject) => {
    listener.once("error", reject);
    listener.listen(0, "127.0.0.1", resolve);
  });
  const { port } = listener.address();
  await new Promise((resolve, reject) => listener.close((error) => error ? reject(error) : resolve()));
  return port;
}

function execute(program, args, options) {
  const outcome = spawnSync(program, args, options);
  if (outcome.error) throw outcome.error;
  if (outcome.status !== 0) {
    if (outcome.stderr) process.stderr.write(outcome.stderr);
    throw new Error(`${program} exited with status ${outcome.status}`);
  }
  return outcome.stdout;
}

const port = await availablePort();
const scratch = await mkdtemp(join(temporaryRoot, "aegis-ac05-"));
const override = join(scratch, "compose.json");
const baseArgs = [
  "compose", "-p", project, "-f", join(root, "compose.yaml"), "-f", override,
  ...(reports ? ["--profile", "reports"] : []),
];
const dnsFolder = join(scratch, "dns");
const dnsFile = join(dnsFolder, "records.json");
const origin = `http://127.0.0.1:${port}`;
const env = { ...process.env, AEGIS_API_PORT: String(port), AEGIS_API_BIND_ADDRESS: "127.0.0.1" };
const password = () => randomBytes(32).toString("base64url");
const operatorPassword = password();
const firstAdminPassword = password();
const operator = "ac05-operator";
const member = "ac05-member";
const firstAdmin = "ac05-first-admin";
const cli = (args, ...passwords) => execute("docker", [
  ...baseArgs, "exec", "-T", "api", "python", "-m", "app.cli", ...args,
], { env, input: passwords.join("\n") + "\n", encoding: "utf8", stdio: ["pipe", "pipe", "pipe"] });

let composeConfigured = false;
try {
  await mkdir(dnsFolder, { mode: 0o755 });
  await writeFile(dnsFile, "{}", { mode: 0o644 });
  const secrets = {};
  for (const role of ["superuser", "migrator", "runtime", "worker"]) {
    const name = `aegis_db_${role}_password`;
    const file = join(scratch, name);
    await writeFile(file, password(), { mode: 0o644 });
    secrets[name] = { file };
  }
  const testEnvironment = {
    AEGIS_ENVIRONMENT: "development",
    AEGIS_PUBLIC_ORIGIN: origin,
    AEGIS_SESSION_COOKIE_SECURE: "true",
    // Synthetic intake only (DR-002): never enabled in production, which refuses it.
    ...(reports ? { AEGIS_REPORT_INTAKE_ENABLED: "true" } : {}),
  };
  await writeFile(override, JSON.stringify({
    secrets,
    services: {
      migrate: { image: `${project}-api`, environment: testEnvironment },
      api: {
        image: `${project}-api`,
        pull_policy: "never",
        environment: {
          ...testEnvironment,
          AEGIS_DNS_RESOLVER: "fake",
          AEGIS_DNS_FAKE_RECORDS_FILE: "/aegis-test-dns/records.json",
        },
        volumes: [{ type: "bind", source: dnsFolder, target: "/aegis-test-dns", read_only: true }],
      },
      ...(reports ? {
        worker: {
          image: `${project}-api`, pull_policy: "never",
          environment: { ...testEnvironment, AEGIS_REPORT_WORKER_POLL_SECONDS: "0.5" },
        },
      } : {}),
    },
  }));
  composeConfigured = true;
  execute("docker", [...baseArgs, "build", "migrate"], { env, stdio: "inherit" });
  if (reports) {
    // The worker serves no HTTP: wait for the API, then start the worker. The test waits
    // for processed reports, which proves the worker runs.
    execute("docker", [...baseArgs, "up", "-d", "--wait", "--wait-timeout", "180", "postgres", "api"], { env, stdio: "inherit" });
    execute("docker", [...baseArgs, "up", "-d", "--no-deps", "worker"], { env, stdio: "inherit" });
  } else {
    execute("docker", [...baseArgs, "up", "-d", "--wait", "--wait-timeout", "180"], { env, stdio: "inherit" });
  }

  cli(["bootstrap", "--login", operator], operatorPassword);
  cli(["create-account", "--as", operator, "--login", firstAdmin], operatorPassword, firstAdminPassword);
  cli(["create-account", "--as", operator, "--login", member], operatorPassword, password());
  function createTenant(name, admin) {
    const output = cli(["create-tenant", "--as", operator, "--name", name, "--admin", admin], operatorPassword);
    const id = output.match(/\(([0-9a-f-]{36})\)/i)?.[1];
    if (!id) throw new Error("The operator CLI did not return a tenant ID.");
    return id;
  }
  if (reports) {
    for (const name of ["WP009 Reports", "WP009 Other", "WP009 Unverified"]) createTenant(name, operator);
    cli(["add-member", "--as", operator, "--tenant", createTenant("WP009 Viewer", firstAdmin), "--login", operator, "--role", "viewer"], operatorPassword);
  } else {
    cli(["add-member", "--as", operator, "--tenant", createTenant("AC05 Viewer", firstAdmin), "--login", operator, "--role", "viewer"], operatorPassword);
    cli(["add-member", "--as", operator, "--tenant", createTenant("AC05 Admin", operator), "--login", member, "--role", "viewer"], operatorPassword);
    for (const name of ["AC05 Demotion", "AC05 Revocation"]) {
      cli(["add-member", "--as", operator, "--tenant", createTenant(name, firstAdmin), "--login", operator, "--role", "tenant_admin"], operatorPassword);
    }
  }
  execute(process.execPath, ["node_modules/playwright/cli.js", "test", "--config", "playwright.live.config.ts"], {
    cwd: frontend,
    stdio: "inherit",
    env: {
      ...env,
      AEGIS_LIVE_TEST_ORIGIN: origin,
      AEGIS_LIVE_TEST_BROWSER: browser,
      AEGIS_LIVE_TEST_SUITE: suite,
      AEGIS_LIVE_TEST_FIXTURES: join(root, "backend", "tests", "fixtures", "reports"),
      AEGIS_LIVE_TEST_DNS_FILE: dnsFile,
      AEGIS_LIVE_TEST_PASSWORD: operatorPassword,
      AEGIS_LIVE_TEST_ADMIN_PASSWORD: firstAdminPassword,
    },
  });
} finally {
  try {
    if (composeConfigured) {
      execute("docker", [...baseArgs, "down", "--volumes"], { env, stdio: "inherit" });
      const image = `${project}-api`;
      if (spawnSync("docker", ["image", "inspect", image], { stdio: "ignore" }).status === 0) {
        execute("docker", ["image", "rm", image], { stdio: "inherit" });
      }
    }
  } finally {
    const resolved = await realpath(scratch);
    if (dirname(resolved) !== temporaryRoot || !basename(resolved).startsWith("aegis-ac05-")) {
      throw new Error("Unexpected temporary directory. Resolve it before cleanup.");
    }
    await rm(resolved, { recursive: true, force: true });
  }
}
