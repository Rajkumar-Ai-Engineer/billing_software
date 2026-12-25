-- =============================================================================
-- SRI DHANAM MOTORS EV - Supabase PostgreSQL Schema Migration
-- Migration: 08_add_labour_charge.sql
-- Description: Adds optional labour_charge and labour_description columns to
--              public.invoices for Service Bills. Safe & idempotent for existing
--              historical records (defaults to 0.00 and empty string).
-- =============================================================================

ALTER TABLE public.invoices
    ADD COLUMN IF NOT EXISTS labour_charge NUMERIC(12, 2) NOT NULL DEFAULT 0.00;

ALTER TABLE public.invoices
    ADD COLUMN IF NOT EXISTS labour_description TEXT NOT NULL DEFAULT '';
