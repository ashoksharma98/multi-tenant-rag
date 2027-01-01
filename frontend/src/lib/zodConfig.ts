import { z } from "zod";

// Our Content-Security-Policy forbids generated code, which zod would otherwise
// try. main.tsx imports this first: schemas read the setting when they are created.
z.config({ jitless: true });
