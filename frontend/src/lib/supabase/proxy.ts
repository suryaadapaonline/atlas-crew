import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { readSupabasePublicConfig } from "@/lib/supabase/config";

export interface UpdatedSession {
  response: NextResponse;
  userId: string | null;
}

export async function updateSession(request: NextRequest): Promise<UpdatedSession> {
  let response = NextResponse.next({ request });
  let config: ReturnType<typeof readSupabasePublicConfig>;
  try {
    config = readSupabasePublicConfig();
  } catch {
    return { response, userId: null };
  }

  const supabase = createServerClient(config.url, config.anonKey, {
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll: (cookieValues) => {
        cookieValues.forEach(({ name, value }) => request.cookies.set(name, value));
        response = NextResponse.next({ request });
        cookieValues.forEach(({ name, value, options }) =>
          response.cookies.set(name, value, options),
        );
      },
    },
  });

  try {
    const { data, error } = await supabase.auth.getClaims();
    const subject = data?.claims?.sub;
    return {
      response,
      userId: !error && typeof subject === "string" ? subject : null,
    };
  } catch {
    // Protected server layouts make the final access decision on network errors.
  }
  return { response, userId: null };
}
