use ag::dataloader::{DataLoader, HashMapCache};
use async_graphql as ag;
use axum::{Json, Router, routing::post};
use std::{
    collections::HashMap,
    sync::{
        Arc, OnceLock,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    time::{Duration, Instant},
};

const POSTS: &str =
    "SELECT title, author_id FROM posts WHERE cohort = $1 ORDER BY position LIMIT 100";
const PAGE: &str = "SELECT title, author_id FROM posts WHERE cohort = split_part($1, ':', 1) AND position >= split_part($1, ':', 2)::int ORDER BY position LIMIT 100";
const AUTHOR: &str = "SELECT id, name FROM authors WHERE id = $1";

// tokio-postgres pipelines concurrently polled queries on the same client.
// Hold the pool leases across the engine loop and bound each client separately.
struct Pipeline {
    clients: Vec<(
        deadpool_postgres::Client,
        tokio_postgres::Statement,
        tokio::sync::Semaphore,
    )>,
    next: AtomicUsize,
    reached_depth: AtomicBool,
}

impl Pipeline {
    async fn open(depth: usize) -> &'static Self {
        static PIPELINE: OnceLock<Pipeline> = OnceLock::new();
        let pool = database();
        let mut clients = Vec::new();
        for _ in 0..pool.status().max_size {
            let client = pool.get().await.unwrap();
            let statement = client.prepare_cached(AUTHOR).await.unwrap();
            clients.push((client, statement, tokio::sync::Semaphore::new(depth)));
        }
        PIPELINE.get_or_init(|| Self {
            clients,
            next: AtomicUsize::new(0),
            reached_depth: AtomicBool::new(false),
        })
    }

    async fn author(&self, id: &str) -> Author {
        let index = self.next.fetch_add(1, Ordering::Relaxed) % self.clients.len();
        let (client, statement, slots) = &self.clients[index];
        let _permit = slots.acquire().await.unwrap();
        if !self.reached_depth.load(Ordering::Relaxed) && slots.available_permits() == 0 {
            self.reached_depth.store(true, Ordering::Relaxed);
        }
        let rows = client.query(statement, &[&id]).await.unwrap();
        Author {
            name: rows[0].get(1),
        }
    }
}

#[derive(Clone, Copy)]
struct Fixture {
    db: Option<&'static deadpool_postgres::Pool>,
    pipeline: Option<&'static Pipeline>,
    size: usize,
    distinct: usize,
    loaded: bool,
    trace: bool,
    work: Duration,
    wait: bool,
}

impl Fixture {
    fn begin(&self) {
        if self.trace {
            println!("0");
        }
    }

    async fn posts(&self, cursor: Option<String>) -> Vec<Post> {
        if let Some(db) = self.db {
            let cohort = self.distinct.to_string();
            let rows = if let Some(cursor) = cursor {
                select(db, PAGE, &cursor).await
            } else if let Some(pipeline) = self.pipeline {
                let client = &pipeline.clients[0].0;
                let statement = client.prepare_cached(POSTS).await.unwrap();
                client.query(&statement, &[&cohort]).await.unwrap()
            } else {
                select(db, POSTS, &cohort).await
            };
            return rows
                .iter()
                .map(|r| Post {
                    title: r.get(0),
                    id: r.get(1),
                })
                .collect();
        }
        self.begin();
        (0..self.size)
            .map(|i| Post {
                title: format!("Post {i}"),
                id: format!("user-{}", i % self.distinct),
            })
            .collect()
    }

    async fn read(&self, count: usize) {
        if self.trace {
            println!("{count}");
        }
        if self.wait {
            tokio::time::sleep(self.work).await;
        } else if !self.work.is_zero() {
            let start = Instant::now();
            while start.elapsed() < self.work {}
        }
    }

    async fn batch(&self, keys: &[String]) -> HashMap<String, Author> {
        if let Some(db) = self.db {
            let rows = select(
                db,
                "SELECT id, name FROM authors WHERE id = ANY($1::text[])",
                &keys,
            )
            .await;
            return rows
                .iter()
                .map(|r| (r.get(0), Author { name: r.get(1) }))
                .collect();
        }
        self.read(keys.len()).await;
        keys.iter().map(|k| (k.clone(), lookup(k))).collect()
    }

    async fn author(&self, id: &str) -> Author {
        if let Some(pipeline) = self.pipeline {
            return pipeline.author(id).await;
        }
        if let Some(db) = self.db {
            let rows = select(db, AUTHOR, &id).await;
            return Author {
                name: rows[0].get(1),
            };
        }
        self.read(1).await;
        lookup(id)
    }
}

async fn select(
    db: &deadpool_postgres::Pool,
    sql: &str,
    key: &(dyn tokio_postgres::types::ToSql + Sync),
) -> Vec<tokio_postgres::Row> {
    let conn = db.get().await.unwrap();
    let stmt = conn.prepare_cached(sql).await.unwrap();
    conn.query(&stmt, &[key]).await.unwrap()
}

fn database() -> &'static deadpool_postgres::Pool {
    use std::env::var;
    static DB: OnceLock<deadpool_postgres::Pool> = OnceLock::new();
    DB.get_or_init(|| {
        let mut config = tokio_postgres::Config::new();
        config
            .host("127.0.0.1")
            .port(var("BENCH_PORT").unwrap().parse().unwrap())
            .user("reader")
            .dbname("postgres")
            .password(var("BENCH_SECRET").unwrap());
        let manager = deadpool_postgres::Manager::new(config, tokio_postgres::NoTls);
        deadpool_postgres::Pool::builder(manager)
            .max_size(var("BENCH_POOL").unwrap().parse().unwrap())
            .build()
            .unwrap()
    })
}

struct Query(Fixture);
struct Post {
    title: String,
    id: String,
}
#[derive(Clone, ag::SimpleObject, juniper::GraphQLObject)]
struct Author {
    name: String,
}
fn lookup(id: &str) -> Author {
    Author {
        name: format!("Name {id}"),
    }
}

impl ag::dataloader::Loader<String> for Fixture {
    type Value = Author;
    type Error = std::convert::Infallible;
    async fn load(&self, keys: &[String]) -> Result<HashMap<String, Author>, Self::Error> {
        Ok(self.batch(keys).await)
    }
}

#[ag::Object]
impl Query {
    async fn hello(&self) -> &'static str {
        self.0.begin();
        "Hello, world!"
    }
    async fn posts(&self, cursor: Option<String>) -> Vec<Post> {
        self.0.posts(cursor).await
    }
}

#[ag::Object]
impl Post {
    async fn title(&self) -> &str {
        &self.title
    }
    async fn author(&self, ctx: &ag::Context<'_>) -> Author {
        let f = ctx.data_unchecked::<Fixture>();
        if f.loaded {
            ctx.data_unchecked::<DataLoader<Fixture, HashMapCache>>()
                .load_one(self.id.clone())
                .await
                .unwrap()
                .unwrap()
        } else {
            f.author(&self.id).await
        }
    }
}

impl dataloader::BatchFn<String, Author> for Fixture {
    async fn load(&mut self, keys: &[String]) -> HashMap<String, Author> {
        self.batch(keys).await
    }
}

struct Context {
    fixture: Fixture,
    loader: Option<dataloader::cached::Loader<String, Author, Fixture>>,
}
impl juniper::Context for Context {}

#[juniper::graphql_object(context = Context)]
impl Query {
    #[graphql(name = "hello")]
    fn greeting(&self) -> &'static str {
        self.0.begin();
        "Hello, world!"
    }
    #[graphql(name = "posts")]
    async fn list(&self, cursor: Option<String>) -> Vec<Post> {
        self.0.posts(cursor).await
    }
}

#[juniper::graphql_object(context = Context)]
impl Post {
    #[graphql(name = "title")]
    fn label(&self) -> &str {
        &self.title
    }
    #[graphql(name = "author")]
    async fn writer(&self, context: &Context) -> Author {
        if let Some(loader) = &context.loader {
            loader.load(self.id.clone()).await
        } else {
            context.fixture.author(&self.id).await
        }
    }
}

enum Engine {
    Async(ag::Schema<Query, ag::EmptyMutation, ag::EmptySubscription>),
    Juniper(
        juniper::RootNode<
            Query,
            juniper::EmptyMutation<Context>,
            juniper::EmptySubscription<Context>,
        >,
    ),
}

impl Engine {
    async fn execute(
        &self,
        f: Fixture,
        query: &str,
        variables: Option<serde_json::Value>,
    ) -> String {
        match self {
            Self::Async(schema) => {
                let mut request = ag::Request::new(query);
                if let Some(vars) = variables {
                    request = request.variables(ag::Variables::from_json(vars));
                }
                if f.loaded {
                    let loader = DataLoader::with_cache(f, tokio::spawn, HashMapCache::default());
                    request = request.data(loader);
                }
                serde_json::to_string(&schema.execute(request).await).unwrap()
            }
            Self::Juniper(schema) => {
                let context = Context {
                    fixture: f,
                    loader: f.loaded.then(|| dataloader::cached::Loader::new(f)),
                };
                let vars = variables.map(|v| serde_json::from_value(v).unwrap());
                let request = juniper::http::GraphQLRequest::new(query.to_owned(), None, vars);
                serde_json::to_string(&request.execute(schema, &context).await).unwrap()
            }
        }
    }
}

fn main() {
    let mut builder = match std::env::var("BENCH_TOKIO_THREADS") {
        Ok(n) => {
            let mut builder = tokio::runtime::Builder::new_multi_thread();
            builder.worker_threads(n.parse().unwrap());
            builder
        }
        Err(_) => tokio::runtime::Builder::new_current_thread(),
    };
    builder.enable_all().build().unwrap().block_on(run());
}

async fn run() {
    let args: Vec<_> = std::env::args().collect();
    let mode = &args[2];
    let pipeline = if let Some(depth) = args[6].strip_prefix("pipeline-") {
        assert_eq!(args[1], "engine");
        assert_eq!(args[7], "{posts{title author{name}}}");
        assert!(!mode.ends_with("-loader") && matches!(depth, "1" | "8"));
        Some(Pipeline::open(depth.parse().unwrap()).await)
    } else {
        None
    };
    let f = Fixture {
        db: (args[6] == "postgres" || pipeline.is_some()).then(database),
        pipeline,
        size: args[3].parse().unwrap(),
        distinct: args[4].parse().unwrap(),
        loaded: mode.ends_with("-loader"),
        work: Duration::from_micros(args[5].parse().unwrap()),
        trace: args[6].starts_with("trace"),
        wait: args[6].ends_with("-io"),
    };
    let engine = match mode.trim_end_matches("-loader") {
        "async-graphql" => Engine::Async(
            ag::Schema::build(Query(f), ag::EmptyMutation, ag::EmptySubscription)
                .data(f)
                .finish(),
        ),
        "juniper" => Engine::Juniper(juniper::RootNode::new(
            Query(f),
            juniper::EmptyMutation::new(),
            juniper::EmptySubscription::new(),
        )),
        _ => panic!("unknown engine"),
    };
    if args[1] == "engine" {
        let query = &args[7];
        let expected = engine.execute(f, query, None).await;
        if let Some(pipeline) = pipeline {
            assert!(
                pipeline.reached_depth.load(Ordering::Relaxed),
                "pipeline did not fill"
            );
        }
        for n in &args[8..] {
            let start = Instant::now();
            for _ in 0..n.parse::<usize>().unwrap() {
                assert_eq!(engine.execute(f, query, None).await, expected);
            }
            println!("{}", start.elapsed().as_nanos());
        }
        println!("{expected}");
        return;
    }
    let engine = Arc::new(engine);
    let app = Router::new().route(
        "/graphql",
        post(
            move |Json(mut body): Json<HashMap<String, serde_json::Value>>| async move {
                let variables = body.remove("variables");
                (
                    [("content-type", "application/json")],
                    engine
                        .execute(f, body["query"].as_str().unwrap(), variables)
                        .await,
                )
            },
        ),
    );
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", args[1].parse::<u16>().unwrap()))
        .await
        .unwrap();
    axum::serve(listener, app).await.unwrap();
}
