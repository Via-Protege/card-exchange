/** @type {import('next').NextConfig} */
const backend = process.env.BACKEND_URL || "http://localhost:8001";
export default {
  // Same-origin API calls: the browser talks to /api/*, Next forwards to the FastAPI backend.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/:path*` }];
  },
};
