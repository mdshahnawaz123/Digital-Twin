import js from "@eslint/js";
import tseslint from "typescript-eslint";

export default tseslint.config(
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    rules: {
      "no-empty": ["error", { "allowEmptyCatch": true }],
      "@typescript-eslint/no-explicit-any": "warn",
      "@typescript-eslint/no-this-alias": ["error", { "allowedNames": ["viewer", "viewerInstance", "self"] }],
      "@typescript-eslint/no-unused-vars": [
        "warn",
        {
          "argsIgnorePattern": "^_",
          "varsIgnorePattern": "^_",
          "caughtErrorsIgnorePattern": "^_"
        }
      ],
    },
  },
  {
    ignores: ["dist/**", "node_modules/**", "coverage/**", "*.mjs", "scripts/**"],
  }
);
