use ag::dataloader::{DataLoader, HashMapCache};
use async_graphql as ag;
use axum::{Json, Router, routing::post};
use std::{
    collections::HashMap,
    sync::Arc,
    time::{Duration, Instant},
};

#[derive(Clone, Copy)]
struct Fixture {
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

    fn posts(&self) -> Vec<Post> {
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
        self.read(keys.len()).await;
        keys.iter().map(|k| (k.clone(), lookup(k))).collect()
    }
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
    async fn posts(&self) -> Vec<Post> {
        self.0.posts()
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
            f.read(1).await;
            lookup(&self.id)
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
    fn list(&self) -> Vec<Post> {
        self.0.posts()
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
            context.fixture.read(1).await;
            lookup(&self.id)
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
    async fn execute(&self, f: Fixture, query: &str) -> String {
        match self {
            Self::Async(schema) => {
                let mut request = ag::Request::new(query);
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
                let request = juniper::http::GraphQLRequest::new(query.to_owned(), None, None);
                serde_json::to_string(&request.execute(schema, &context).await).unwrap()
            }
        }
    }
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let args: Vec<_> = std::env::args().collect();
    let mode = &args[2];
    let f = Fixture {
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
        let expected = engine.execute(f, query).await;
        for n in &args[8..] {
            let start = Instant::now();
            for _ in 0..n.parse::<usize>().unwrap() {
                assert_eq!(engine.execute(f, query).await, expected);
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
            move |Json(body): Json<HashMap<String, String>>| async move {
                (
                    [("content-type", "application/json")],
                    engine.execute(f, &body["query"]).await,
                )
            },
        ),
    );
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", args[1].parse::<u16>().unwrap()))
        .await
        .unwrap();
    axum::serve(listener, app).await.unwrap();
}
