const PROJECTS = {
  staging: 'iseqgaewjpjcxrndibep',
  production: 'jfgiydtrskpqxyorvvbc',
};

const environment = process.argv[2] || '';
const expectedProject = PROJECTS[environment];
const value = process.env.SUPABASE_DB_URL || '';

function validateDatabaseUrl(raw, project) {
  try {
    const url = new URL(raw);
    const username = decodeURIComponent(url.username);
    const directHost = url.hostname === `db.${project}.supabase.co` && username === 'postgres';
    const poolerHost = /^aws-[0-9]+-[a-z0-9-]+\.pooler\.supabase\.com$/.test(url.hostname)
      && username === `postgres.${project}`;
    return ['postgres:', 'postgresql:'].includes(url.protocol)
      && (directHost || poolerHost)
      && Boolean(url.password)
      && url.pathname === '/postgres'
      && ['', '5432', '6543'].includes(url.port)
      && !url.hash
      && url.searchParams.getAll('sslmode').length === 1
      && ['require', 'verify-full'].includes(url.searchParams.get('sslmode'))
      && [...url.searchParams.keys()].every((key) => key === 'sslmode');
  } catch {
    return false;
  }
}

if (!expectedProject) {
  console.error('Choose the allowlisted staging or production Supabase project.');
  process.exitCode = 2;
} else if (!validateDatabaseUrl(value, expectedProject)) {
  console.error(`SUPABASE_DB_URL must use an encrypted owner connection to the ${environment} Supabase project.`);
  process.exitCode = 1;
} else {
  console.log(`Supabase database URL is bound to the ${environment} project.`);
}
