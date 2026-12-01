//! Personal MCP entry point. Authentication and scope checks stay on the workspace server.
use reqwest::{Client, Url};
use rmcp::{
    handler::server::wrapper::Parameters, model::CallToolResult, schemars, tool, tool_router,
    transport::stdio, ServiceExt,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{env, time::Duration};

type Reply = Result<CallToolResult, String>;

#[derive(Clone)]
struct Nudge {
    http: Client,
    base: Url,
    token: String,
}

#[derive(Deserialize, schemars::JsonSchema)]
struct Case {
    number: u64,
}
#[derive(Deserialize, Serialize, schemars::JsonSchema)]
struct Start {
    target: String,
    method: String,
    #[serde(default)]
    subject: String,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Note {
    number: u64,
    body: String,
    kind: Option<String>,
    evidence: Option<u64>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Asset {
    number: u64,
    path: String,
}

#[derive(Deserialize, Serialize, schemars::JsonSchema)]
struct StrategyProposal {
    number: u64,
    source_note: u64,
    instructions: String,
    expected_change: String,
    expected_check: Option<String>,
    counterexample: String,
}

impl Nudge {
    async fn send(&self, path: &str, body: Option<Value>, query: &[(&str, &str)]) -> Reply {
        let url = self.base.join(path).map_err(|e| e.to_string())?;
        let request = match body {
            Some(v) => self.http.post(url).json(&v),
            None => self.http.get(url),
        };
        let response = request
            .query(query)
            .header("Accept", "application/json")
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|e| e.to_string())?
            .error_for_status()
            .map_err(|e| e.to_string())?;
        Ok(CallToolResult::structured(
            response.json::<Value>().await.map_err(|e| e.to_string())?,
        ))
    }
}

#[tool_router(server_handler)]
impl Nudge {
    #[tool(description = "List projects and investigations visible to this identity.")]
    async fn workspace(&self) -> Reply {
        self.send("api/workspace", None, &[]).await
    }
    #[tool(description = "Start a discovery, interview or request for a visible project.")]
    async fn start(&self, Parameters(p): Parameters<Start>) -> Reply {
        self.send("investigations", Some(json!(p)), &[]).await
    }
    #[tool(description = "Read the investigation, evidence notes, proposals and measured results.")]
    async fn investigation(&self, Parameters(p): Parameters<Case>) -> Reply {
        self.send(&format!("investigations/{}", p.number), None, &[])
            .await
    }
    #[tool(
        description = "Propose revised next-check instructions from a recorded failure. A proposal never activates the strategy."
    )]
    async fn propose_strategy(&self, Parameters(p): Parameters<StrategyProposal>) -> Reply {
        self.send(
            &format!("investigations/{}/strategy-proposals", p.number),
            Some(json!(p)),
            &[],
        )
        .await
    }
    #[tool(description = "Read a listed asset at the investigation's pinned Git commit.")]
    async fn read_asset(&self, Parameters(p): Parameters<Asset>) -> Reply {
        self.send(
            &format!("investigations/{}/asset", p.number),
            None,
            &[("path", &p.path)],
        )
        .await
    }
    #[tool(
        description = "Record a statement, 질문, 가설 or 측정 제안. Supply an evidence note ID for hypotheses and measurement proposals."
    )]
    async fn note(&self, Parameters(p): Parameters<Note>) -> Reply {
        self.send(&format!("investigations/{}/notes",p.number),Some(json!({
            "body":p.body,"kind":p.kind.as_deref().unwrap_or("담당자 진술"),"evidence":p.evidence
        })),&[]).await
    }
    #[tool(
        description = "Inspect the registered asset's measured baseline and suggest a reviewable experiment."
    )]
    async fn analyze(&self, Parameters(p): Parameters<Case>) -> Reply {
        self.send(
            &format!("investigations/{}/analyze", p.number),
            Some(json!({})),
            &[],
        )
        .await
    }
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let base = Url::parse(&format!(
        "{}/",
        env::var("NUDGE_URL")?.trim_end_matches('/')
    ))?;
    let local = matches!(base.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"));
    if !(base.scheme() == "https" || (base.scheme() == "http" && local)) {
        return Err("Shared workspaces require HTTPS.".into());
    }
    let mut builder = Client::builder()
        .timeout(Duration::from_secs(150))
        .redirect(reqwest::redirect::Policy::none());
    if let Some(path) = env::var_os("NUDGE_CA_CERT") {
        let pem = std::fs::read(path)?;
        builder = builder.add_root_certificate(reqwest::Certificate::from_pem(&pem)?);
    }
    let http = builder.build()?;
    Nudge {
        http,
        base,
        token: env::var("NUDGE_TOKEN")?,
    }
    .serve(stdio())
    .await?
    .waiting()
    .await?;
    Ok(())
}
