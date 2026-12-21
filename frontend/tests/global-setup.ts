/**
 * Playwright Global Setup
 *
 * Sets up the Docker environment for e2e tests including:
 * - PostgreSQL test database
 * - OAuth provider (Hydra)
 * - Backend API
 * - MeiliSearch
 * - Redis
 */

import { FullConfig } from '@playwright/test';
import { execSync } from 'node:child_process';
import {
  FRONTEND_TEST_CALLBACK_URL,
  FRONTEND_TEST_PORT,
  FRONTEND_TEST_URL,
  getFrontendCorsOrigins,
  CONTAINER_PREFIX,
  BACKEND_TEST_PORT,
  BACKEND_TEST_URL,
  MCP_TEST_CALLBACK_URL,
  MCP_TEST_MOUNT_PATH,
  OAUTH_ADMIN_TEST_PORT,
  OAUTH_UI_TEST_PORT,
  MEILI_TEST_PORT,
  FAKE_INTEGRATIONS_TEST_URL,
  workspaceEnv,
} from './e2e/utils/frontend-test-config';

/** Every redirect URI the Hydra test client must allow. */
const EXPECTED_OAUTH_CALLBACK_URLS = [
  FRONTEND_TEST_CALLBACK_URL,
  MCP_TEST_CALLBACK_URL,
];

type Logger = Pick<Console, 'log' | 'error'>;

type GlobalSetupDependencies = {
  env: NodeJS.ProcessEnv;
  cwd: () => string;
  chdir: (directory: string) => void;
  logger: Logger;
  waitForService: typeof waitForService;
  getDockerComposeCommand: typeof getDockerComposeCommand;
  areServicesRunning: typeof areServicesRunning;
  removeExistingContainers: typeof removeExistingContainers;
  execCommand: typeof execCommand;
  printServiceLogs: typeof printServiceLogs;
  hasExpectedBackendConfig: typeof hasExpectedBackendConfig;
  hasExpectedOAuthClientRedirect: typeof hasExpectedOAuthClientRedirect;
};

function getProjectRoot(currentWorkingDirectory: string): string {
  return currentWorkingDirectory.replace(/[/\\]frontend$/, '');
}

/**
 * Wait for a service to be ready by polling its health endpoint
 */
async function waitForService(
  url: string,
  maxAttempts = 120,
  interval = 3000
): Promise<void> {
  console.log(`Waiting for service: ${url}`);

  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    try {
      const response = await fetch(url);
      // For OAuth auth endpoint, we expect a redirect (3xx) or method not allowed (405)
      // For other endpoints, we expect 200 OK
      if (
        response.ok ||
        (url.includes('/oauth2/auth') &&
          response.status >= 300 &&
          response.status < 400) ||
        (url.includes('/oauth2/auth') && response.status === 405)
      ) {
        console.log(`✅ Service ready: ${url} (status: ${response.status})`);
        return;
      } else {
        console.log(
          `⏳ Service not ready: ${url} (status: ${response.status})`
        );
      }
    } catch (error) {
      console.log(
        `⏳ Service not ready: ${url} (error: ${error instanceof Error ? error.message : String(error)})`
      );
    }

    if (attempt === maxAttempts) {
      throw new Error(
        `❌ Service failed to start after ${maxAttempts} attempts: ${url}`
      );
    }

    console.log(
      `⏳ Attempt ${attempt}/${maxAttempts} - waiting ${interval}ms...`
    );
    await new Promise(resolve => setTimeout(resolve, interval));
  }
}

/**
 * Detect the correct Docker Compose command (v2 plugin vs standalone)
 */
function getDockerComposeCommand(): string {
  try {
    // Try 'docker compose' first (v2 plugin)
    execSync('docker compose version', { stdio: 'pipe' });
    return 'docker compose';
  } catch {
    try {
      // Fall back to 'docker-compose' (standalone)
      execSync('docker-compose version', { stdio: 'pipe' });
      return 'docker-compose';
    } catch {
      throw new Error(
        'Neither "docker compose" nor "docker-compose" is available'
      );
    }
  }
}

/**
 * Execute shell command with error handling
 */
function execCommand(
  command: string,
  description: string,
  projectRoot: string,
  options?: { env?: NodeJS.ProcessEnv; ignoreError?: boolean }
): void {
  console.log(`🔧 ${description}...`);
  try {
    execSync(command, {
      stdio: 'inherit',
      cwd: projectRoot,
      env: options?.env ?? process.env,
    });
    console.log(`✅ ${description} completed`);
  } catch (error) {
    if (options?.ignoreError) {
      console.log(`⚠️  ${description} completed with warnings (ignored)`);
      console.error(`ℹ️  Ignored error details for "${description}":`, error);
    } else {
      console.error(`❌ ${description} failed:`, error);
      throw error;
    }
  }
}

function printServiceLogs(
  dockerComposeCmd: string,
  projectRoot: string,
  env: NodeJS.ProcessEnv
): void {
  execSync(`${dockerComposeCmd} --profile test logs --tail=50`, {
    stdio: 'inherit',
    cwd: projectRoot,
    env,
  });
}

function getDockerTestEnv(env: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  const oauthUiPort = workspaceEnv.OAUTH_UI_TEST_PORT || '3002';
  const oauthPublicPort = workspaceEnv.OAUTH_PUBLIC_TEST_PORT || '4446';
  return {
    ...env,
    ...workspaceEnv,
    OAUTH_CONSENT_URL: `http://localhost:${oauthUiPort}/consent`,
    OAUTH_LOGIN_URL: `http://localhost:${oauthUiPort}/login`,
    OAUTH_UI_PORT: oauthUiPort,
    OAUTH_AUTHORIZATION_URL: `http://localhost:${oauthPublicPort}/oauth2/auth`,
    OAUTH_ISSUER: `http://localhost:${oauthPublicPort}`,
    OAUTH_PUBLIC_URL: `http://localhost:${oauthPublicPort}`,
    FRONTEND_URL: FRONTEND_TEST_URL,
    FRONTEND_PORT: FRONTEND_TEST_PORT,
    CORS_ORIGINS: getFrontendCorsOrigins(),
    // The backend is published on this workspace's own port, so its public
    // base URL — and with it the MCP OAuth callback registered with Hydra —
    // has to follow it rather than the compose default of port 8000.
    WEBHOOK_BASE_URL: BACKEND_TEST_URL,
    MCP_MOUNT_PATH: MCP_TEST_MOUNT_PATH,
  };
}

function hasExpectedBackendConfig(
  frontendUrl: string,
  projectRoot: string
): boolean {
  try {
    const result = execSync(
      `docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' ${CONTAINER_PREFIX}-backend`,
      {
        encoding: 'utf8',
        stdio: 'pipe',
        cwd: projectRoot,
      }
    );

    return (
      result.includes(`FRONTEND_URL=${frontendUrl}`) &&
      result.includes(`WEBHOOK_BASE_URL=${BACKEND_TEST_URL}`) &&
      result.includes('ENABLE_TEST_INTEGRATION_SEEDING=true') &&
      /^GOOGLE_ENCRYPTION_KEY=.+$/m.test(result)
    );
  } catch {
    return false;
  }
}

async function hasExpectedOAuthClientRedirect(
  callbackUrls: string[]
): Promise<boolean> {
  try {
    const url = `http://localhost:${OAUTH_ADMIN_TEST_PORT}/admin/clients/test-client-id`;
    console.log(
      `Checking client at ${url} expecting callbacks: ${callbackUrls.join(', ')}`
    );
    const response = await fetch(url);

    if (!response.ok) {
      console.log(
        `Client check failed: ${response.status} ${response.statusText}`
      );
      return false;
    }

    const client = (await response.json()) as { redirect_uris?: string[] };
    console.log(`Found client redirect uris:`, client.redirect_uris);
    const registered = client.redirect_uris ?? [];
    const hasMatch = callbackUrls.every(callback =>
      registered.includes(callback)
    );
    console.log(`Matched? ${hasMatch}`);
    return hasMatch;
  } catch (err) {
    console.error(`Client check error:`, err);
    return false;
  }
}

/**
 * Force-remove any existing containers that share names with the test-profile
 * containers.  This prevents "name already in use" errors when switching from
 * the dev profile to the test profile (or vice versa).
 */
function removeExistingContainers(): void {
  // All container_name values used by test-profile services in docker-compose.yml
  const containerNames = [
    `${CONTAINER_PREFIX}-postgres`,
    `${CONTAINER_PREFIX}-redis`,
    `${CONTAINER_PREFIX}-meilisearch`,
    `${CONTAINER_PREFIX}-oauth`,
    `${CONTAINER_PREFIX}-oauth-login-consent`,
    `${CONTAINER_PREFIX}-oauth-init`,
    `${CONTAINER_PREFIX}-oauth-provider-volume-init`,
    `${CONTAINER_PREFIX}-backend`,
    `${CONTAINER_PREFIX}-google-worker`,
  ];

  console.log(
    '🧹 Force-removing any pre-existing containers with test names...'
  );
  for (const name of containerNames) {
    try {
      execSync(`docker rm -f ${name}`, { stdio: 'pipe' });
      console.log(`  ✅ Removed container: ${name}`);
    } catch {
      // Container didn't exist — that's fine, ignore the error
    }
  }
}

/**
 * Check if Docker services are already running
 */
function areServicesRunning(
  dockerComposeCmd: string,
  projectRoot: string,
  env: NodeJS.ProcessEnv
): boolean {
  try {
    const result = execSync(
      `${dockerComposeCmd} --profile test ps --services --filter "status=running"`,
      {
        encoding: 'utf8',
        stdio: 'pipe',
        cwd: projectRoot,
        env,
      }
    );

    const runningServices = new Set(result.trim().split('\n').filter(Boolean));

    const expectedServices = [
      'database',
      'oauth-provider',
      'backend',
      'meilisearch',
      'redis',
      'google-worker',
      'immich-worker',
      'fake-integrations',
    ];

    return expectedServices.every(service => runningServices.has(service));
  } catch {
    return false;
  }
}

function createDefaultDependencies(): GlobalSetupDependencies {
  return {
    env: process.env,
    cwd: () => process.cwd(),
    chdir: directory => process.chdir(directory),
    logger: console,
    waitForService,
    getDockerComposeCommand,
    areServicesRunning,
    removeExistingContainers,
    execCommand,
    printServiceLogs,
    hasExpectedBackendConfig,
    hasExpectedOAuthClientRedirect,
  };
}

function restartDockerServices(
  dependencies: GlobalSetupDependencies,
  dockerComposeCmd: string,
  projectRoot: string,
  dockerTestEnv: NodeJS.ProcessEnv
): void {
  dependencies.removeExistingContainers();

  dependencies.execCommand(
    `${dockerComposeCmd} --profile test --env-file .env.test down --remove-orphans`,
    'Cleaning up existing containers',
    projectRoot,
    { env: dockerTestEnv }
  );

  dependencies.execCommand(
    `${dockerComposeCmd} --profile test --env-file .env.test up -d --build`,
    'Starting Docker services',
    projectRoot,
    { env: dockerTestEnv, ignoreError: true }
  );
}

async function ensureLocalDockerServices(
  dependencies: GlobalSetupDependencies,
  dockerComposeCmd: string,
  projectRoot: string,
  dockerTestEnv: NodeJS.ProcessEnv
): Promise<void> {
  const servicesRunning = dependencies.areServicesRunning(
    dockerComposeCmd,
    projectRoot,
    dockerTestEnv
  );
  const backendConfigMatches = servicesRunning
    ? dependencies.hasExpectedBackendConfig(FRONTEND_TEST_URL, projectRoot)
    : false;
  const oauthClientMatches = servicesRunning
    ? await dependencies.hasExpectedOAuthClientRedirect(
        EXPECTED_OAUTH_CALLBACK_URLS
      )
    : false;

  if (servicesRunning && backendConfigMatches && oauthClientMatches) {
    dependencies.logger.log(
      '📋 Docker services already running, skipping startup...'
    );
    dependencies.logger.log('🔍 Verifying service health...');
    return;
  }

  if (servicesRunning) {
    dependencies.logger.log(
      '♻️ Docker services are running with stale frontend/OAuth config, restarting them...'
    );
  }

  restartDockerServices(
    dependencies,
    dockerComposeCmd,
    projectRoot,
    dockerTestEnv
  );
  dependencies.logger.log('🔍 Verifying service health...');
}

async function verifyCoreServiceHealth(
  dependencies: GlobalSetupDependencies
): Promise<void> {
  dependencies.logger.log('🔍 Checking backend API readiness...');
  await dependencies.waitForService(
    `http://localhost:${BACKEND_TEST_PORT}/api/health/ready`
  );

  dependencies.logger.log('🔍 Checking OAuth provider health...');
  await dependencies.waitForService(
    `http://localhost:${OAUTH_ADMIN_TEST_PORT}/health/ready`
  );

  // Hydra answers the authorize request with a redirect to this UI, so the
  // OAuth flow in auth.setup is connection-reset until it is listening on its
  // host port — a healthy Hydra on its own proves nothing about that hop.
  dependencies.logger.log('🔍 Checking OAuth login-consent UI health...');
  await dependencies.waitForService(
    `http://localhost:${OAUTH_UI_TEST_PORT}/health`
  );

  dependencies.logger.log('🔍 Checking fake integrations health...');
  await dependencies.waitForService(`${FAKE_INTEGRATIONS_TEST_URL}/health`);

  dependencies.logger.log('🔍 Waiting for OAuth client to be created...');
  const maxRetries = 20;
  for (let i = 0; i < maxRetries; i++) {
    const hasClient = await dependencies.hasExpectedOAuthClientRedirect(
      EXPECTED_OAUTH_CALLBACK_URLS
    );
    if (hasClient) {
      break;
    }
    if (i === maxRetries - 1) {
      throw new Error('Timeout waiting for OAuth client initialization');
    }
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
}

function handleGlobalSetupFailure(
  dependencies: GlobalSetupDependencies,
  error: unknown,
  dockerComposeCmd: string,
  projectRoot: string,
  dockerTestEnv: NodeJS.ProcessEnv
): never | void {
  dependencies.logger.error('❌ Global setup failed:', error);

  if (dependencies.env.CI) {
    dependencies.logger.log(
      '🧪 Docker failed in CI, enabling mock mode for tests'
    );
    dependencies.env.USE_MOCK_BACKEND = 'true';
    return;
  }

  try {
    dependencies.logger.log('📋 Docker service logs:');
    dependencies.printServiceLogs(dockerComposeCmd, projectRoot, dockerTestEnv);
  } catch (logError) {
    dependencies.logger.error('Failed to retrieve logs:', logError);
  }

  throw error;
}

export async function runGlobalSetup(
  dependencies: GlobalSetupDependencies = createDefaultDependencies()
): Promise<void> {
  const projectRoot = getProjectRoot(dependencies.cwd());

  dependencies.logger.log('🚀 Starting Playwright Global Setup...');

  if (dependencies.env.SKIP_DOCKER_SETUP === 'true') {
    dependencies.logger.log(
      '⏭️ Skipping Docker setup (SKIP_DOCKER_SETUP=true)'
    );
    dependencies.logger.log('🧪 Running tests with mocked backend services');
    return;
  }

  dependencies.chdir(projectRoot);

  const dockerComposeCmd = dependencies.getDockerComposeCommand();
  const dockerTestEnv = getDockerTestEnv(dependencies.env);
  dependencies.logger.log(
    `🐳 Using Docker Compose command: ${dockerComposeCmd}`
  );

  try {
    if (dependencies.env.CI) {
      dependencies.logger.log(
        '🏗️ CI environment detected - services should already be running'
      );
      dependencies.logger.log('🔍 Verifying service health...');
    } else {
      await ensureLocalDockerServices(
        dependencies,
        dockerComposeCmd,
        projectRoot,
        dockerTestEnv
      );
    }

    await verifyCoreServiceHealth(dependencies);

    dependencies.logger.log('🔍 Checking MeiliSearch health...');
    await dependencies.waitForService(
      `http://localhost:${MEILI_TEST_PORT}/health`
    );

    dependencies.logger.log('✅ All services are ready!');
    dependencies.logger.log('🎉 Global setup completed successfully!');
  } catch (error) {
    return handleGlobalSetupFailure(
      dependencies,
      error,
      dockerComposeCmd,
      projectRoot,
      dockerTestEnv
    );
  }
}

async function globalSetup(_config: FullConfig) {
  await runGlobalSetup();
}

export default globalSetup;
