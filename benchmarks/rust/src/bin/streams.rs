use async_graphql::{EmptyMutation, Object, Schema, Subscription};
use axum::serve::ListenerExt;
use axum::{Json, Router, body::Body, http::HeaderMap, response::IntoResponse, routing::post};
use juniper::{
    futures::{SinkExt, Stream, StreamExt, channel::mpsc, stream},
    graphql_object, graphql_subscription,
};
use serde_json::{Value, json};
use std::{convert::Infallible, pin::Pin, sync::Arc};

struct Query;
struct Events(i32);
#[Object]
impl Query {
    async fn nums(&self) -> Vec<i32> {
        vec![1, 2, 3]
    }
}
#[Subscription]
impl Events {
    async fn count(&self) -> impl Stream<Item = i32> {
        stream::iter(1..=self.0)
    }
}
struct JRoot;
struct JEvents(i32);
#[graphql_object]
impl JRoot {
    fn nums() -> Vec<i32> {
        vec![1, 2, 3]
    }
}
type Counts = Pin<Box<dyn Stream<Item = i32> + Send>>;
#[graphql_subscription]
impl JEvents {
    async fn count(&self) -> Counts {
        Box::pin(stream::iter(1..=self.0))
    }
}
type Juniper = juniper::RootNode<JRoot, juniper::EmptyMutation<()>, JEvents>;
enum Engine {
    Async(Schema<Query, EmptyMutation, Events>),
    Juniper(Juniper),
}

async fn events(engine: Arc<Engine>, headers: HeaderMap, body: Value) -> axum::response::Response {
    if headers
        .get("authorization")
        .is_none_or(|v| v != "Bearer test")
    {
        return axum::http::StatusCode::FORBIDDEN.into_response();
    }
    let (mut tx, rx) = mpsc::channel::<Result<String, Infallible>>(1);
    tokio::spawn(async move {
        match &*engine {
            Engine::Async(schema) => {
                let mut events = schema.execute_stream(body["query"].as_str().unwrap());
                while let Some(value) = events.next().await {
                    let data = serde_json::to_string(&value).unwrap();
                    if tx
                        .send(Ok(format!("event: next\ndata: {data}\n\n")))
                        .await
                        .is_err()
                    {
                        return;
                    }
                }
            }
            Engine::Juniper(schema) => {
                let request = juniper::http::GraphQLRequest::new(
                    body["query"].as_str().unwrap().to_owned(),
                    None,
                    None,
                );
                let (value, errors) = juniper::http::resolve_into_stream(&request, schema, &())
                    .await
                    .unwrap();
                assert!(errors.is_empty());
                let juniper::Value::Object(fields) = value else {
                    panic!()
                };
                for (name, value) in fields {
                    let juniper::Value::Scalar(mut events) = value else {
                        panic!()
                    };
                    while let Some(event) = events.next().await {
                        let data = json!({"data":{(name.clone()):event.unwrap()}});
                        if tx
                            .send(Ok(format!("event: next\ndata: {data}\n\n")))
                            .await
                            .is_err()
                        {
                            return;
                        }
                    }
                }
            }
        }
        let _ = tx.send(Ok("event: complete\ndata:\n\n".into())).await;
    });
    (
        [("content-type", "text/event-stream")],
        Body::from_stream(rx),
    )
        .into_response()
}

#[tokio::main]
async fn main() {
    let args: Vec<_> = std::env::args().collect();
    let count = args.get(3).map_or(2, |n| n.parse().unwrap());
    let engine = Arc::new(match args[2].as_str() {
        "juniper" => Engine::Juniper(Juniper::new(
            JRoot,
            juniper::EmptyMutation::new(),
            JEvents(count),
        )),
        "async-graphql" => Engine::Async(Schema::new(Query, EmptyMutation, Events(count))),
        _ => panic!(),
    });
    let app = Router::new().route(
        "/graphql",
        post(move |headers: HeaderMap, Json(body): Json<Value>| {
            events(engine.clone(), headers, body)
        }),
    );
    let listener = tokio::net::TcpListener::bind(format!("127.0.0.1:{}", args[1]))
        .await
        .unwrap();
    axum::serve(
        listener.tap_io(|socket| socket.set_nodelay(true).unwrap()),
        app,
    )
    .await
    .unwrap();
}
