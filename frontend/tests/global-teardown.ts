/**
 * Playwright Global Teardown
 *
 * Cleans up the Docker environment after all e2e tests complete.
 * Only runs cleanup in CI or when explicitly requested.
 */

import { execSync } from 'child_process';

import { workspaceEnv } from './e2e/utils/frontend-test-config';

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
  env: NodeJS.ProcessEnv
): void {
  console.log(`🔧 ${description}...`);
  try {
    execSync(command, {
      stdio: 'inherit',
      // globalTeardown() chdir's to project root; keep exec cwd consistent
      cwd: process.cwd(),
      env,
    });
    console.log(`✅ ${description} completed`);
  } catch (error) {
    console.error(`❌ ${description} failed:`, error);
    // Don't throw in teardown - log and continue
  }
}

function composeEnvFor(env: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  return env.CI ? env : { ...env, ...workspaceEnv };
}

type GlobalTeardownDependencies = {
  env: NodeJS.ProcessEnv;
  cwd: () => string;
  chdir: (directory: string) => void;
  logger: Pick<Console, 'log' | 'error'>;
  getDockerComposeCommand: typeof getDockerComposeCommand;
  execCommand: typeof execCommand;
};

function createDefaultDependencies(): GlobalTeardownDependencies {
  return {
    env: process.env,
    cwd: () => process.cwd(),
    chdir: directory => process.chdir(directory),
    logger: console,
    getDockerComposeCommand,
    execCommand,
  };
}

export async function runGlobalTeardown(
  dependencies: GlobalTeardownDependencies = createDefaultDependencies()
): Promise<void> {
  const { env, logger } = dependencies;
  logger.log('🧹 Starting Playwright Global Teardown...');

  // Change to project root directory
  const projectRoot = dependencies.cwd().replace(/[/\\]frontend$/, '');
  dependencies.chdir(projectRoot);

  // Only cleanup in CI or when CLEANUP_AFTER_TESTS is set
  const shouldCleanup = env.CI || env.CLEANUP_AFTER_TESTS === 'true';

  if (!shouldCleanup) {
    logger.log(
      '🏠 Local development mode - keeping services running for faster subsequent test runs'
    );
    logger.log('💡 Set CLEANUP_AFTER_TESTS=true to force cleanup');
    return;
  }

  try {
    logger.log('🛑 Stopping Docker services...');

    // Detect the correct Docker Compose command
    const dockerComposeCmd = dependencies.getDockerComposeCommand();
    logger.log(`🐳 Using Docker Compose command: ${dockerComposeCmd}`);
    const dockerTestEnv = composeEnvFor(env);

    // Stop and remove containers, networks, and volumes
    dependencies.execCommand(
      `${dockerComposeCmd} --profile test --env-file .env.test down --volumes --remove-orphans`,
      'Stopping and cleaning up Docker services',
      dockerTestEnv
    );

    // Optional: Clean up any dangling images (only in CI)
    if (env.CI) {
      dependencies.execCommand(
        'docker image prune -f',
        'Cleaning up dangling Docker images',
        dockerTestEnv
      );
    }

    logger.log('✅ Global teardown completed successfully!');
  } catch (error) {
    logger.error('❌ Global teardown encountered errors:', error);
    // Don't fail the test run due to cleanup issues
  }
}

export default function globalTeardown(): Promise<void> {
  return runGlobalTeardown();
}
