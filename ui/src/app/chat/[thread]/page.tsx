"use client";

import { use } from "react";

import { ChatView } from "@/app/chat/chat-view";

export default function ChatPage({ params }: { params: Promise<{ thread: string }> }) {
  const { thread } = use(params);
  return <ChatView threadId={decodeURIComponent(thread)} />;
}
