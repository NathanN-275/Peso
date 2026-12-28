const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { spawnSync } = require('node:child_process');

const SCANNER_VERSION = '8.30.1';
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
// Approved by Nathan on October 30, 2026.
// Exact reviewed scope: docs/deployment/public-identifier-review-20261030.md.
// Immutable occurrence pins, not a prefix/rule/file allowlist. Any byte change
// requires review; never reconstruct these pins from the current source.
const REVIEWED_OCCURRENCES = [
  // Public Render service ID for Option A isolated staging rehearsal API (2026-12-26).
  {
    "file": "scripts/check_staging_activation.py",
    "line": 85,
    "startColumn": 2,
    "endColumn": 63,
    "fileSha256": "38e8078bae5e00cb4e6eb97a108f34791cba0ba7bc21153a878a4d1fc5ae5a24",
    "lineSha256": "892739173a9f2c19bfced4929f090e3bd496479d5ee47b2bf93a446b0e810945",
    "redactedMatch": "REVIEWED_REHEARSAL_API_SERVICE_ID = \"REDACTED\"",
    "classification": "reviewed-public-resource-id"
  },
  // Nathan approved this exact public widget fingerprint on November 17, 2026.
  {
    "file": "config/staging-web-release-binding.json",
    "line": 12,
    "startColumn": 5,
    "endColumn": 98,
    "fileSha256": "d47124051176287bd2ba081162c350902fbf148a7b9a3c70e5b668cbe9ba3e65",
    "lineSha256": "2eb82450c4f118d00057e8433a404fe104f6a79bd33e74b6952c5cb7b8c5052a",
    "redactedMatch": "turnstile_site_key_sha256\": \"REDACTED\"",
    "classification": "reviewed-public-key-fingerprint"
  },
  // Verified dedicated staging occurrence; see staging-public-identifier-review-20261117.md.
  {
    "file": "config/staging-web-release-binding.json",
    "line": 9,
    "startColumn": 5,
    "endColumn": 47,
    "fileSha256": "d47124051176287bd2ba081162c350902fbf148a7b9a3c70e5b668cbe9ba3e65",
    "lineSha256": "247ff2f461b42d8eca2c173eac91fac5a8140cc5da4908fa2865947d530b8d42",
    "redactedMatch": "api_service_id\": \"REDACTED\"",
    "classification": "reviewed-public-resource-id"
  },
  {
    "file": "config/render-beta-release-binding.json",
    "line": 7,
    "startColumn": 5,
    "endColumn": 47,
    "fileSha256": "c462f9367ecaf422ecc3927b241d0658854965f11fb7bd1ff6b2dfd0248e3135",
    "lineSha256": "247ff2f461b42d8eca2c173eac91fac5a8140cc5da4908fa2865947d530b8d42",
    "redactedMatch": "api_service_id\": \"REDACTED\"",
    "classification": "reviewed-public-resource-id"
  },
  {
    "file": "backend/tests/test_private_media_grants_postgres.py",
    "line": 60,
    "startColumn": 8,
    "endColumn": 68,
    "fileSha256": "361c516ab904bf421895eb9804be1b0e3dc70cd618dc216675ddaac38b629909",
    "lineSha256": "87e743f3b762d33561da389bc8a07b156f36fd23058ec688e851f198a180a262",
    "redactedMatch": "auth_source_commit='REDACTED'",
    "classification": "reviewed-public-source-revision"
  },
  {
    "file": "config/combined-web-release-binding.json",
    "line": 7,
    "startColumn": 5,
    "endColumn": 47,
    "fileSha256": "d2c36edc9d6a72297fec9dce2ea4ff73459dd99f66b7d3f5d28d7ba908f0e822",
    "lineSha256": "989652b57f02f72f851a492ef9a6ac494c797ef2a24c9df55a64c8fdb1ca3f35",
    "redactedMatch": "api_service_id\": \"REDACTED\"",
    "classification": "reviewed-public-resource-id"
  },
  {
    "file": "supabase/migrations/20261026173152_private_media_provider_session_decision.sql",
    "line": 48,
    "startColumn": 12,
    "endColumn": 76,
    "fileSha256": "fd7e09a635b9e1e4c5cff76f85036077b7bfbfd4cc49e77577e8927bc6152840",
    "lineSha256": "ed234739ade209f79d29d0794625a67fabffeb8b4810e1f691ad6e95665389a1",
    "redactedMatch": "p.auth_source_commit = 'REDACTED'",
    "classification": "reviewed-public-source-revision"
  },
  // Reviewed public GoTrue v2.200.0 release commit in candidate migration (2026-12-28).
  {
    "file": "supabase/candidates/20261228000100_private_media_auth_v2_200_0.sql",
    "line": 35,
    "startColumn": 12,
    "endColumn": 76,
    "fileSha256": "68927e003085c0ac4a34ac82420af7a9f996775822623084dc693c40d5a7aa03",
    "lineSha256": "deca5a5483a204275a616b757aaed5b0d12b88306d74126f7f25e8ed80e056b5",
    "redactedMatch": "p.auth_source_commit = 'REDACTED'",
    "classification": "reviewed-public-source-revision"
  }
];

function isReviewedOccurrence(finding, file, snapshot, version) {
  const reviewed = REVIEWED_OCCURRENCES.find(entry => entry.file === file && entry.line === finding.StartLine);
  if (version !== SCANNER_VERSION || !reviewed ||
      !['reviewed-public-resource-id', 'reviewed-public-source-revision', 'reviewed-public-key-fingerprint'].includes(reviewed.classification) ||
      finding.RuleID !== 'generic-api-key' ||
      finding.StartLine !== reviewed.line || finding.EndLine !== reviewed.line ||
      finding.StartColumn !== reviewed.startColumn || finding.EndColumn !== reviewed.endColumn ||
      finding.Secret !== 'REDACTED' || finding.Match !== reviewed.redactedMatch ||
      !Array.isArray(finding.Tags) || finding.Tags.length > 0 || finding.SymlinkFile !== '') return false;
  const bytes = fs.readFileSync(path.join(snapshot, file));
  const line = bytes.toString('utf8').split('\n')[reviewed.line - 1];
  return sha256(bytes) === reviewed.fileSha256 && typeof line === 'string' && sha256(line) === reviewed.lineSha256;
}

// Scan committed bytes, never local dotenv files, dependencies or untracked notes.
// This supplements history scanning; it does not certify rotated credentials or purged refs.
function scanCommittedSource({ repo, sha, evidenceRoot, runScanner }) {
  if (!/^[a-f0-9]{40}$/.test(sha ?? '')) throw new Error('An exact source SHA is required.');
  function git(...args) {
    const result = spawnSync('git', ['-C', repo, ...args], { maxBuffer: 128 * 1024 * 1024 });
    if (result.status !== 0) throw new Error('Cannot read the selected source commit.');
    return result.stdout;
  }
  if (git('rev-parse', `${sha}^{commit}`).toString().trim() !== sha) throw new Error('Source is not a commit.');
  const sourceTree = git('rev-parse', `${sha}^{tree}`).toString().trim();
  const entries = git('ls-tree', '-r', '-z', '--long', sha).toString().split('\0').filter(Boolean);
  if (entries.length === 0) throw new Error('Source snapshot is empty.');
  const inventory = entries.map(entry => {
    const match = entry.match(/^(100644|100755) blob [a-f0-9]{40}\s+(\d+)\t(.+)$/s);
    if (!match) throw new Error('Source snapshot must contain only regular files.');
    return { bytes: Number(match[2]), file: match[3] };
  });
  const archive = git('archive', '--format=tar', sha);
  fs.mkdirSync(evidenceRoot, { recursive: true, mode: 0o700 });
  const directory = fs.mkdtempSync(path.join(evidenceRoot, 'run-'));
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'peso-committed-source-'));
  const evidence = {
    schemaVersion: 2, sourceSha: sha, sourceTree, archiveSha256: sha256(archive),
    scriptSha256: sha256(fs.readFileSync(__filename)),
    inputFiles: inventory.length, inputBytes: inventory.reduce((n, entry) => n + entry.bytes, 0),
    scannedBytes: null, findingCount: null, scannerExitCode: null, outcome: 'error',
  };
  const policy = {
    schemaVersion: 1, sourceSha: sha, sourceTree, archiveSha256: evidence.archiveSha256,
    scriptSha256: evidence.scriptSha256, outcome: 'error', exitCode: 1,
    classifiedCount: 0, blockingCount: null, findings: [],
    authority: 'Nathan approved docs/deployment/public-identifier-review-20261030.md and docs/deployment/staging-public-identifier-review-20261117.md',
    reviewedOccurrences: REVIEWED_OCCURRENCES.map(({ redactedMatch, ...entry }) => ({ rule: 'generic-api-key', ...entry })),
  };
  try {
    const snapshot = path.join(temporary, 'source');
    fs.mkdirSync(snapshot);
    const archivePath = path.join(temporary, 'source.tar');
    fs.writeFileSync(archivePath, archive);
    if (spawnSync('tar', ['-xf', archivePath, '-C', snapshot]).status !== 0) throw new Error('Archive extraction failed.');
    for (const entry of inventory) {
      const stat = fs.lstatSync(path.join(snapshot, entry.file));
      if (!stat.isFile() || stat.size !== entry.bytes) throw new Error('Archive coverage differs from the source tree.');
    }
    // Explicit defaults and empty ignore file: snapshot scanning must not inherit
    // local config, historical fingerprints, baselines or inline allow comments.
    const config = path.join(temporary, 'defaults.toml');
    const ignore = path.join(temporary, 'empty.ignore');
    fs.writeFileSync(config, '[extend]\nuseDefault = true\n');
    fs.writeFileSync(ignore, '');
    const env = { ...process.env, NO_COLOR: '1' };
    delete env.GITLEAKS_CONFIG;
    delete env.GITLEAKS_CONFIG_TOML;
    let scanner = runScanner;
    if (scanner) evidence.scannerVersion = 'test-double';
    else {
      const version = spawnSync('gitleaks', ['version'], { encoding: 'utf8', env });
      if (version.status !== 0 || version.stdout.trim() !== SCANNER_VERSION) throw new Error('Required scanner version is unavailable.');
      evidence.scannerVersion = version.stdout.trim();
      scanner = (args, options) => spawnSync('gitleaks', args, options);
    }
    const report = path.join(temporary, 'redacted-report.json');
    const args = ['dir', '--redact=100', '--no-banner', '--no-color', '--ignore-gitleaks-allow',
      '--config', config, '--gitleaks-ignore-path', ignore,
      '--report-format', 'json', '--report-path', report, snapshot];
    const result = scanner(args, { cwd: temporary, encoding: 'utf8', env, maxBuffer: 16 * 1024 * 1024 });
    evidence.scannerExitCode = result.status;
    evidence.scannedBytes = Number((result.stderr ?? '').match(/scanned ~(\d+) bytes\b/)?.[1] ?? 0);
    if (![0, 1].includes(result.status)) throw new Error('Scanner execution failed.');
    const reportBytes = fs.readFileSync(report);
    evidence.scannerReportSha256 = sha256(reportBytes);
    const findings = JSON.parse(reportBytes.toString('utf8'));
    if (!Array.isArray(findings)) throw new Error('Invalid scanner report.');
    evidence.findingCount = findings.length;
    // Do not retain Match, Secret, commits/messages or raw scanner output in CI artifacts.
    const sanitized = findings.map(finding => {
      if (!finding || typeof finding.RuleID !== 'string' || !finding.RuleID ||
          typeof finding.File !== 'string' || !Number.isSafeInteger(finding.StartLine) || finding.StartLine <= 0) {
        throw new Error('Invalid finding metadata.');
      }
      const file = path.isAbsolute(finding.File) ? path.relative(snapshot, finding.File) : finding.File;
      if (!inventory.some(entry => entry.file === file)) throw new Error('Finding outside the committed snapshot.');
      return { rule: finding.RuleID, file, startLine: finding.StartLine,
        endLine: Number.isSafeInteger(finding.EndLine) ? finding.EndLine : null,
        startColumn: Number.isSafeInteger(finding.StartColumn) ? finding.StartColumn : null,
        endColumn: Number.isSafeInteger(finding.EndColumn) ? finding.EndColumn : null };
    });
    const findingsBytes = JSON.stringify(sanitized, null, 2) + '\n';
    fs.writeFileSync(path.join(directory, 'findings.json'), findingsBytes);
    evidence.findingsSha256 = sha256(findingsBytes);
    if (!Number.isSafeInteger(evidence.scannedBytes) || evidence.scannedBytes <= 0) {
      throw new Error('Scanner returned invalid byte coverage.');
    }
    if ((result.status === 0) !== (findings.length === 0)) throw new Error('Scanner result contradicts its report.');
    evidence.outcome = findings.length ? 'findings' : 'clean';
    const classifiedOccurrences = new Set();
    policy.findings = sanitized.map((metadata, index) => {
      const occurrence = `${metadata.file}:${metadata.startLine}`;
      const reviewed = !classifiedOccurrences.has(occurrence) &&
        isReviewedOccurrence(findings[index], metadata.file, snapshot, evidence.scannerVersion);
      if (reviewed) classifiedOccurrences.add(occurrence);
      return { ...metadata, classification: reviewed ? REVIEWED_OCCURRENCES.find(entry => entry.file === metadata.file && entry.line === metadata.startLine).classification : 'blocking' };
    });
    policy.classifiedCount = policy.findings.filter(f =>
      ['reviewed-public-resource-id', 'reviewed-public-source-revision', 'reviewed-public-key-fingerprint'].includes(f.classification)).length;
    policy.blockingCount = policy.findings.length - policy.classifiedCount;
    policy.outcome = policy.blockingCount ? 'blocked' : findings.length
      ? 'accepted-with-reviewed-nonsecret-findings' : 'clean';
    policy.exitCode = policy.blockingCount ? 1 : 0;
  } catch {
    // Errors and malformed outputs never become successful empty scans. No raw
    // provider/scanner content is copied into an error string or console output.
    policy.outcome = 'error';
    policy.exitCode = 1;
  } finally {
    Object.assign(policy, { scannerVersion: evidence.scannerVersion ?? null,
      scannerExitCode: evidence.scannerExitCode, rawFindingCount: evidence.findingCount,
      scannedBytes: evidence.scannedBytes, scannerReportSha256: evidence.scannerReportSha256 ?? null,
      findingsSha256: evidence.findingsSha256 ?? null });
    const policyBytes = JSON.stringify(policy, null, 2) + '\n';
    fs.writeFileSync(path.join(directory, 'policy.json'), policyBytes);
    evidence.policySha256 = sha256(policyBytes);
    evidence.policyOutcome = policy.outcome;
    evidence.policyExitCode = policy.exitCode;
    fs.writeFileSync(path.join(directory, 'coverage.json'), JSON.stringify(evidence, null, 2) + '\n');
    fs.rmSync(temporary, { recursive: true, force: true });
  }
  return { exitCode: policy.exitCode, directory, evidence };
}

if (require.main === module) {
  try {
    const repo = process.cwd();
    const head = spawnSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).stdout.trim();
    const sha = process.argv[2] ?? process.env.GITHUB_SHA ?? head;
    if (process.env.CI && sha !== head) throw new Error('CI checkout does not match the source SHA.');
    const result = scanCommittedSource({ repo, sha,
      evidenceRoot: process.argv[3] ?? path.join(repo, 'artifacts', 'source-secret-scan') });
    console.log(JSON.stringify({ sourceSha: sha, outcome: result.evidence.outcome,
      rawScannerExitCode: result.evidence.scannerExitCode,
      policyOutcome: result.evidence.policyOutcome, policyExitCode: result.exitCode,
      scannedBytes: result.evidence.scannedBytes, findings: result.evidence.findingCount, evidence: result.directory }));
    process.exitCode = result.exitCode;
  } catch {
    console.error('Committed-source secret scan failed before producing accepted coverage.');
    process.exitCode = 1;
  }
}

module.exports = { scanCommittedSource };
