import type { Sql } from 'postgres'

export async function configureChatReadonlyRole(client: Sql) {
  const password = process.env.CHAT_RO_PASSWORD
  if (!password || !/^[A-Za-z0-9._~-]{16,}$/.test(password)) {
    throw new Error(
      'CHAT_RO_PASSWORD must contain at least 16 URL-safe characters (A-Z, a-z, 0-9, ., _, ~, -)',
    )
  }

  const passwordLiteral = password.replaceAll("'", "''")
  await client.unsafe(`ALTER ROLE chat_ro WITH LOGIN PASSWORD '${passwordLiteral}'`)
}

// Optional: only deployments that run mcp-server/ set MCP_RO_PASSWORD. Without it the role stays
// without a password and cannot log in.
export async function configureMcpReadonlyRole(client: Sql) {
  const password = process.env.MCP_RO_PASSWORD
  if (!password) return
  if (!/^[A-Za-z0-9._~-]{24,}$/.test(password)) {
    throw new Error('MCP_RO_PASSWORD must contain at least 24 URL-safe characters (A-Z, a-z, 0-9, ., _, ~, -)')
  }
  await client.unsafe(`ALTER ROLE mcp_ro WITH LOGIN PASSWORD '${password}'`)
}
